"""
Ultra HRP Dashboard — Data Processing Script
Reads from project subfolders: HRP line list, ANC line list, Redcap linelist
Generates data.js for the frontend dashboard.
"""
import os, glob, json, time, sys, re, datetime
import pandas as pd
import numpy as np
import openpyxl

sys.stdout.reconfigure(encoding='utf-8')

WORKSPACE = os.path.dirname(os.path.abspath(__file__))
HRP_DIR = os.path.join(WORKSPACE, "HRP line list")
ANC_DIR = os.path.join(WORKSPACE, "ANC line list")
LOCATION_DIR = os.path.join(WORKSPACE, "Location Hirarchy") if os.path.exists(os.path.join(WORKSPACE, "Location Hirarchy")) else os.path.join(WORKSPACE, "Location Hierarchy")
DELIVERY_DIR = os.path.join(WORKSPACE, "Delivery linelist")

def discover_excel_files(file_patterns, fallback_dirs=None):
    """
    Search for Excel files matching patterns in:
    1. WORKSPACE subdirectories (e.g., '2025-26', '2026-27')
    2. WORKSPACE root
    3. Any specified fallback directories (e.g., 'HRP line list')
    Filters out temporary lock files (~$*) and non-source files.
    """
    candidates = []
    if isinstance(file_patterns, str):
        file_patterns = [file_patterns]
    if isinstance(fallback_dirs, str):
        fallback_dirs = [fallback_dirs]
    elif fallback_dirs is None:
        fallback_dirs = []

    # 1. Search in subdirectories of WORKSPACE (e.g. 2025-26, 2026-27)
    for pat in file_patterns:
        candidates.extend(glob.glob(os.path.join(WORKSPACE, "*", pat)))
        candidates.extend(glob.glob(os.path.join(WORKSPACE, pat)))

    # 2. Search in fallback directories
    for fdir in fallback_dirs:
        if fdir and os.path.exists(fdir):
            for pat in file_patterns:
                candidates.extend(glob.glob(os.path.join(fdir, pat)))
                candidates.extend(glob.glob(os.path.join(fdir, "*", pat)))
            candidates.extend(glob.glob(os.path.join(fdir, "*.xlsx")))

    seen = set()
    result = []
    for f in sorted(candidates):
        bname = os.path.basename(f)
        if bname.startswith("~$") or not (bname.endswith(".xlsx") or bname.endswith(".xls")):
            continue
        # Avoid picking up generated/actual linelist sheets as raw reports
        if "Actual line list" in f or "UHRP Line List" in bname:
            continue
        norm_path = os.path.abspath(f)
        if norm_path not in seen:
            seen.add(norm_path)
            result.append(norm_path)
    return result

def format_to_dd_mmyyyy(val):
    """Format any date representation to strict DD-MM-YYYY string."""
    if val is None or pd.isna(val):
        return '-'
    if isinstance(val, (datetime.datetime, datetime.date)):
        return val.strftime('%d-%m-%Y')
    s = str(val).strip()
    if s in ('', 'nan', 'None', 'NaT', '-'):
        return '-'
    # Check if already in DD-MM-YYYY
    m_ddmmyyyy = re.match(r'^(\d{1,2})[-/](\d{1,2})[-/](\d{4})$', s)
    if m_ddmmyyyy:
        d, m, y = m_ddmmyyyy.groups()
        return f"{int(d):02d}-{int(m):02d}-{y}"
    # Check YYYY-MM-DD
    m_yyyymmdd = re.match(r'^(\d{4})[-/](\d{1,2})[-/](\d{1,2})', s)
    if m_yyyymmdd:
        y, m, d = m_yyyymmdd.groups()
        return f"{int(d):02d}-{int(m):02d}-{y}"
    return s

def parse_date_to_datetime(val):
    """Parse string or date representation into a datetime object."""
    if val is None or pd.isna(val):
        return None
    if isinstance(val, datetime.datetime):
        return val
    if isinstance(val, datetime.date):
        return datetime.datetime(val.year, val.month, val.day)
    s = str(val).strip()
    if s in ('', 'nan', 'None', 'NaT', '-'):
        return None
    m_ddmmyyyy = re.match(r'^(\d{1,2})[-/](\d{1,2})[-/](\d{4})$', s)
    if m_ddmmyyyy:
        d, m, y = m_ddmmyyyy.groups()
        try:
            return datetime.datetime(int(y), int(m), int(d))
        except:
            return None
    m_yyyymmdd = re.match(r'^(\d{4})[-/](\d{1,2})[-/](\d{1,2})', s)
    if m_yyyymmdd:
        y, m, d = m_yyyymmdd.groups()
        try:
            return datetime.datetime(int(y), int(m), int(d))
        except:
            return None
    return None

def get_fiscal_year(date_val, default='2025-26'):
    """Determine fiscal year string (e.g. '2025-26', '2026-27') from any date string or object."""
    if not date_val or date_val is None or str(date_val).strip() in ('', 'nan', 'None', 'NaT', '-'):
        return default
    s = str(date_val).strip()
    # Check YYYY-MM-DD or YYYY-MM
    m_yyyy = re.match(r'^(\d{4})[-/](\d{1,2})', s)
    if m_yyyy:
        y, month = int(m_yyyy.group(1)), int(m_yyyy.group(2))
        if month >= 4:
            return f"{y}-{str(y+1)[2:]}"
        else:
            return f"{y-1}-{str(y)[2:]}"
    # Check DD-MM-YYYY
    m_dd = re.match(r'^\d{1,2}[-/](\d{1,2})[-/](\d{4})', s)
    if m_dd:
        month, y = int(m_dd.group(1)), int(m_dd.group(2))
        if month >= 4:
            return f"{y}-{str(y+1)[2:]}"
        else:
            return f"{y-1}-{str(y)[2:]}"
    # Search for any 4 digits
    m_any = re.search(r'(\d{4})', s)
    if m_any:
        y = int(m_any.group(1))
        return f"{y}-{str(y+1)[2:]}"
    return default

def is_mo_str(s):
    """Detect if designation string corresponds to a Medical Officer / Doctor."""
    if not s or s is None: return False
    sl = str(s).lower().strip()
    if sl in ('mo', 'lmo', 'pgmo', 'doctor', 'gynecologist'):
        return True
    return any(k in sl for k in ['medical officer', 'gynecologist', 'doctor', 'lmo', 'pgmo', 'specialist', 'mbbs']) or sl.startswith('mo')

def clean_mo_str(s):
    """Normalize designation to compact abbreviation to optimize JSON payload size."""
    if not s or s is None: return None
    sl = str(s).strip().lower()
    if sl in ('', 'nan', 'none', 'select', '-'): return None
    if sl in ('mo', 'lmo', 'pgmo', 'doctor', 'gynecologist') or sl.startswith('mo') or any(k in sl for k in ['medical officer', 'gynecologist', 'doctor', 'lmo', 'pgmo', 'specialist', 'mbbs']):
        return 'MO'
    if 'community' in sl or 'cho' in sl:
        return 'CHO'
    if 'nurse' in sl or 'anm' in sl:
        return 'ANM'
    if 'lhv' in sl:
        return 'LHV'
    if 'no (' in sl or 'nursing officer' in sl:
        return 'NO'
    if 'unknown' in sl:
        return 'Unk'
    return str(s).strip()[:15]

def trim_trailing_none(lst):
    """Trim trailing None and '-' values from fixed-length visit arrays to cut JSON payload by 20MB+."""
    if not lst: return []
    last_idx = -1
    for i in range(len(lst) - 1, -1, -1):
        if lst[i] is not None and lst[i] != '-' and lst[i] != '':
            last_idx = i
            break
    if last_idx == -1: return []
    return lst[:last_idx + 1]

def read_file_metadata(file_path, from_row=3, to_row=4):
    """Read From Date / To Date metadata from an Excel report."""
    wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
    sheet = wb[wb.sheetnames[0]]
    meta = {}
    for r in range(1, 7):
        row = next(sheet.iter_rows(min_row=r, max_row=r, min_col=1, max_col=5, values_only=True))
        vals = [str(v) for v in row if v is not None]
        if r == from_row:
            meta['from_date'] = vals[1] if len(vals) > 1 else ''
        if r == to_row:
            meta['to_date'] = vals[1] if len(vals) > 1 else ''
    wb.close()
    return meta

def load_excel_fast(file_path, skip_rows=0, use_cols=None):
    """Memory-efficient and fast row-by-row Excel loader using openpyxl read_only mode."""
    wb = openpyxl.load_workbook(file_path, read_only=True, data_only=True)
    sheet = wb[wb.sheetnames[0]]
    rows_iter = sheet.iter_rows(values_only=True)
    
    # Skip initial rows
    for _ in range(skip_rows):
        next(rows_iter)
        
    # Get header row
    headers = next(rows_iter)
    
    # Determine which indices to extract
    if use_cols is not None:
        if all(isinstance(x, int) for x in use_cols):
            use_indices = use_cols
            col_names = []
            for idx in use_indices:
                if idx < len(headers) and headers[idx] is not None:
                    col_names.append(headers[idx])
                else:
                    col_names.append(f"Col{idx}")
        else:
            # use_cols is a list of strings
            header_map = {str(h).strip().lower(): i for i, h in enumerate(headers) if h is not None}
            use_indices = []
            col_names = []
            for col_name in use_cols:
                c_low = col_name.strip().lower()
                if c_low in header_map:
                    use_indices.append(header_map[c_low])
                    col_names.append(headers[header_map[c_low]])
                else:
                    # Fuzzy match
                    found = False
                    for h_low, idx in header_map.items():
                        if c_low in h_low or h_low in c_low:
                            use_indices.append(idx)
                            col_names.append(headers[idx])
                            found = True
                            break
                    if not found:
                        use_indices.append(9999) # placeholder
                        col_names.append(col_name)
    else:
        use_indices = list(range(len(headers)))
        col_names = headers
        
    # Make col_names unique to avoid pandas duplicate columns issue
    seen = {}
    unique_col_names = []
    for col in col_names:
        c_str = str(col)
        if c_str in seen:
            seen[c_str] += 1
            unique_col_names.append(f"{c_str}.{seen[c_str]}")
        else:
            seen[c_str] = 0
            unique_col_names.append(c_str)
            
    data = []
    for row in rows_iter:
        row_data = []
        for idx in use_indices:
            if idx < len(row):
                row_data.append(row[idx])
            else:
                row_data.append(None)
        data.append(row_data)
        
    wb.close()
    return pd.DataFrame(data, columns=unique_col_names)

def clean_str(v):
    if pd.isna(v) or v is None: return ''
    return re.sub(r'\s+', ' ', str(v).strip().lower())

def clean_mobile(v):
    if pd.isna(v) or v is None: return ''
    s = re.sub(r'[^0-9]', '', str(v).split('.')[0])
    if len(s) == 12 and s.startswith('91'): s = s[2:]
    if len(s) == 10 and s not in ('9999999999', '0000000000'): return s
    return ''

def clean_v_key(s):
    if not s or pd.isna(s): return ''
    s = re.sub(r'\s*\(\d+\)\*?$', '', str(s)).strip().lower()
    return re.sub(r'[^a-z0-9]', '', s)

def clean_phone(v):
    if not v or pd.isna(v): return ''
    s = str(v).split('.')[0].strip()
    digits = re.sub(r'[^0-9]', '', s)
    if len(digits) == 10:
        return digits
    elif len(digits) > 10 and digits.startswith('91') and len(digits) == 12:
        return digits[2:]
    elif len(digits) >= 10:
        return digits[-10:]
    return digits if len(digits) >= 7 else ''

def norm_sub_key(s):
    if not s or pd.isna(s): return ''
    s = str(s).lower()
    s = re.sub(r'^(shc|sc|phc|chc)\s*', '', s)
    s = re.sub(r'\s*(new|old)$', '', s)
    s = re.sub(r'[^a-z0-9]', '', s)
    return s.strip()

def load_location_hierarchy(loc_dir):
    """Load Location Hierarchy workbook to map (block, subcentre) -> facility_name, village -> (facility, subcentre), ANM/CHO contacts, and shc_master."""
    if not os.path.exists(loc_dir):
        return {}, {}, {}, {}, []
    loc_files = [f for f in os.listdir(loc_dir) if f.endswith('.xlsx') and not f.startswith('~$')]
    if not loc_files:
        return {}, {}, {}, {}, []
    loc_path = os.path.join(loc_dir, loc_files[0])
    try:
        wb = openpyxl.load_workbook(loc_path, data_only=True)
        sub_map = {}
        village_map = {}
        anm_map = {}
        cho_map = {}
        shc_master_dict = {}

        # 1. Village list
        if 'Village list' in wb.sheetnames:
            s = wb['Village list']
            for r in s.iter_rows(min_row=3, values_only=True):
                b_raw = str(r[3] or '').strip()
                fac_raw = str(r[6] or '').strip()
                sub_raw = str(r[10] or '').strip()
                b = b_raw.lower()
                fac = fac_raw.title()
                sub = sub_raw.title()
                sub_lower = sub.lower()
                if (
                    b not in ('blank', 'none', 'nan', '')
                    and fac_raw.lower() not in ('blank', 'none', 'nan', '')
                    and sub_lower not in ('blank', 'none', 'nan', '')
                ):
                    b_title = b_raw.title()
                    shc_master_dict[(b_title.lower(), fac.lower(), sub_lower)] = {
                        'b': b_title,
                        'phc': fac,
                        'sub': sub,
                    }
                if sub_lower and sub_lower not in ('blank', 'none', 'nan', ''):
                    sub_map[(b, sub_lower)] = fac
                    sub_map[sub_lower] = fac
                    c_sub = sub_lower.replace('shc ', '').replace('sc ', '').replace('shc', '').strip()
                    if c_sub:
                        sub_map[(b, c_sub)] = fac
                        sub_map[c_sub] = fac

                # Village mappings (Cols 14 and 16 if present)
                v1 = str(r[14] or '').strip() if len(r) > 14 else ''
                v2 = str(r[16] or '').strip() if len(r) > 16 else ''
                for v in [v1, v2]:
                    if v and v.lower() not in ('none', 'nan', '', 'blank'):
                        cv = clean_v_key(v)
                        if cv:
                            village_map[(b, cv)] = (fac, sub)
                            village_map[cv] = (fac, sub)

        # 2. Redcap Village list (if present)
        if 'Redcap Village list' in wb.sheetnames:
            s = wb['Redcap Village list']
            for r in s.iter_rows(min_row=2, values_only=True):
                if len(r) >= 4 and r[3]:
                    orig = str(r[3]).strip()
                    parts = orig.split('/')
                    if len(parts) >= 3:
                        b = parts[0].strip().lower()
                        sub = parts[1].strip().title()
                        v = str(r[2] or parts[-1]).strip()
                        cv = clean_v_key(v)
                        sub_lower = sub.lower()
                        fac = sub_map.get((b, sub_lower)) or sub_map.get(sub_lower) or ''
                        if cv:
                            village_map[(b, cv)] = (fac, sub)
                            village_map[cv] = (fac, sub)

        # 3. CHO
        if 'CHO' in wb.sheetnames:
            s = wb['CHO']
            for r in s.iter_rows(min_row=4, values_only=True):
                b = str(r[2] or '').strip().lower()
                fac = str(r[3] or '').strip().title()
                sub = str(r[4] or '').strip()
                cho_name = str(r[5] or '').strip().title()
                cho_phone = clean_phone(r[7])
                if sub and sub.lower() not in ('blank', 'none', 'nan', ''):
                    sub_lower = sub.lower()
                    sub_map[(b, sub_lower)] = fac
                    sub_map[sub_lower] = fac
                    c_sub = sub_lower.replace('shc ', '').replace('sc ', '').replace('shc', '').strip()
                    if c_sub:
                        sub_map[(b, c_sub)] = fac
                        sub_map[c_sub] = fac
                nsub = norm_sub_key(sub)
                if nsub and (cho_name or cho_phone):
                    info = {'name': cho_name, 'phone': cho_phone}
                    cho_map[(b, nsub)] = info
                    if nsub not in cho_map:
                        cho_map[nsub] = info

        # 4. ANM
        if 'ANM' in wb.sheetnames:
            s = wb['ANM']
            for r in s.iter_rows(min_row=4, values_only=True):
                b = str(r[2] or '').strip().lower()
                fac = str(r[3] or '').strip().title()
                sub = str(r[4] or '').strip()
                anm_name = str(r[5] or '').strip().title()
                anm_phone = clean_phone(r[7])
                if sub and sub.lower() not in ('blank', 'none', 'nan', ''):
                    sub_lower = sub.lower()
                    sub_map[(b, sub_lower)] = fac
                    sub_map[sub_lower] = fac
                    c_sub = sub_lower.replace('shc ', '').replace('sc ', '').replace('shc', '').strip()
                    if c_sub:
                        sub_map[(b, c_sub)] = fac
                        sub_map[c_sub] = fac
                nsub = norm_sub_key(sub)
                if nsub and (anm_name or anm_phone):
                    info = {'name': anm_name, 'phone': anm_phone}
                    anm_map[(b, nsub)] = info
                    if nsub not in anm_map:
                        anm_map[nsub] = info

        # 5. HR Directory (additional CHOs)
        if 'HR_Directory_15-Mar-2023_11-49-' in wb.sheetnames:
            s = wb['HR_Directory_15-Mar-2023_11-49-']
            for r in s.iter_rows(min_row=2, values_only=True):
                fac = str(r[1] or '').strip()
                desig = str(r[5] or '').strip().upper()
                name = str(r[4] or '').strip().title()
                phone = clean_phone(r[8])
                nsub = norm_sub_key(fac)
                if 'CHO' in desig and nsub and (name or phone):
                    if nsub not in cho_map:
                        cho_map[nsub] = {'name': name, 'phone': phone}

        wb.close()
        shc_master = sorted(shc_master_dict.values(), key=lambda x: (x['b'], x['phc'], x['sub']))
        print(f"  Loaded {len(sub_map)} subcenters, {len(village_map)} villages, {len(anm_map)} ANM contacts, {len(cho_map)} CHO contacts, {len(shc_master)} master SHCs.")
        return sub_map, village_map, anm_map, cho_map, shc_master
    except Exception as e:
        print(f"  Warning loading location hierarchy: {e}")
        return {}, {}, {}, {}, []

def get_hr_contacts(b_str, sub_str, vil_str, anm_map, cho_map, village_to_loc_map):
    """Retrieve ANM and CHO contact details based on block, subcenter, and fallback village."""
    b = str(b_str or '').lower().strip()
    nsub = norm_sub_key(sub_str)

    anm = anm_map.get((b, nsub)) or anm_map.get(nsub)
    cho = cho_map.get((b, nsub)) or cho_map.get(nsub)

    if (not anm or not cho) and vil_str and vil_str not in ('Unknown', 'N/A', '', 'Nan', 'None'):
        cv = clean_v_key(vil_str)
        v_res = village_to_loc_map.get((b, cv)) or village_to_loc_map.get(cv)
        if v_res and v_res[1]:
            v_nsub = norm_sub_key(v_res[1])
            if not anm:
                anm = anm_map.get((b, v_nsub)) or anm_map.get(v_nsub)
            if not cho:
                cho = cho_map.get((b, v_nsub)) or cho_map.get(v_nsub)

    anm_name = anm['name'] if anm and anm.get('name') else ''
    anm_phone = anm['phone'] if anm and anm.get('phone') else ''
    cho_name = cho['name'] if cho and cho.get('name') else ''
    cho_phone = cho['phone'] if cho and cho.get('phone') else ''

    return anm_name, anm_phone, cho_name, cho_phone

def load_delivery_linelist(del_dir=None):
    """Load Delivery Line List report from workspace (including FY subdirectories)."""
    fallback = [del_dir] if del_dir else [DELIVERY_DIR]
    del_files = discover_excel_files(["Delivery_Line_List_Report*.xlsx", "Delivery_Line_List*.xlsx"], fallback_dirs=fallback)
    if not del_files:
        print("  ⚠️ No Delivery Line List files found.")
        return {}, {'2025-26': {}, '2026-27': {}}, {'2025-26': {}, '2026-27': {}}

    delivery_map = {}
    monthly_stats = {
        '2025-26': {},
        '2026-27': {}
    }
    delivery_type_stats = {
        '2025-26': {},
        '2026-27': {}
    }

    for del_path in del_files:
        try:
            print(f"  → Loading Delivery Line List: {os.path.basename(del_path)}")
            wb = openpyxl.load_workbook(del_path, read_only=True, data_only=True)
            sheet = wb[wb.sheetnames[0]]
            rows_iter = sheet.iter_rows(values_only=True)
            for _ in range(8):
                next(rows_iter)
            headers = [str(c or '').strip() for c in next(rows_iter)]

            mpid_idx = headers.index('MPID') if 'MPID' in headers else 6
            del_at_idx = headers.index('Delivery At') if 'Delivery At' in headers else 15
            fac_type_idx = headers.index('Facility Type(Govt/Pvt)') if 'Facility Type(Govt/Pvt)' in headers else 18
            fac_name_idx = headers.index('Facility Name') if 'Facility Name' in headers else 19
            bp_adm_idx = headers.index('BP At Admission') if 'BP At Admission' in headers else 20
            hb_adm_idx = headers.index('HB on LR admission') if 'HB on LR admission' in headers else 28
            del_type_idx = headers.index('Type of Delivery') if 'Type of Delivery' in headers else 27
            del_date_idx = headers.index('Date of Delivery') if 'Date of Delivery' in headers else 35
            reg_date_idx = headers.index('Registration Date') if 'Registration Date' in headers else 13
            lmp_indices = [i for i, h in enumerate(headers) if 'lmp' in str(h).lower()]
            lmp_idx = lmp_indices[0] if lmp_indices else 12
            mat_death_indices = [i for i, h in enumerate(headers) if 'maternal death' in h.lower()]
            mat_death_idx = mat_death_indices[0] if mat_death_indices else 58

            b_idx = headers.index('Health Block') if 'Health Block' in headers else 2
            sub_idx = headers.index('Health Sub Centre Name') if 'Health Sub Centre Name' in headers else 4
            vil_idx = headers.index('Village') if 'Village' in headers else 5

            reg_cutoff = datetime.datetime(2025, 4, 1)

            for r in rows_iter:
                # 1. Monthly delivery & post term (>42 weeks) statistics directly from delivery line list
                raw_d = r[del_date_idx] if del_date_idx < len(r) else None
                raw_lmp = r[lmp_idx] if lmp_idx < len(r) else None
                raw_reg = r[reg_date_idx] if reg_date_idx < len(r) else None
                b_str = str(r[b_idx] or '').strip().title() if b_idx < len(r) else 'Unknown'

                dt_del = parse_date_to_datetime(raw_d)
                dt_lmp = parse_date_to_datetime(raw_lmp)
                dt_reg = parse_date_to_datetime(raw_reg)
                if dt_del:
                    del_fy = f"{dt_del.year}-{str(dt_del.year+1)[-2:]}" if dt_del.month >= 4 else f"{dt_del.year-1}-{str(dt_del.year)[-2:]}"
                    if del_fy in monthly_stats and dt_lmp:
                        ga_days = (dt_del - dt_lmp).days
                        if 140 <= ga_days <= 330:
                            # Monthly Post Term Deliveries chart only includes registrations on/after 1 April 2025
                            if dt_reg and dt_reg >= reg_cutoff:
                                m_str = f"{dt_del.month:02d}"
                                for scope in ['All', b_str]:
                                    monthly_stats[del_fy].setdefault(scope, {})
                                    monthly_stats[del_fy][scope].setdefault(m_str, {'tot': 0, 'late': 0})
                                    monthly_stats[del_fy][scope][m_str]['tot'] += 1
                                    if ga_days > 294: # >42 weeks (Post Term)
                                        monthly_stats[del_fy][scope][m_str]['late'] += 1

                        # Track Type of Delivery (Column AB)
                        raw_dtype = str(r[del_type_idx] or '').strip() if del_type_idx < len(r) else ''
                        dt_code = normalize_delivery_type_code(raw_dtype)
                        dt_label_map = {
                            'C': 'Caesarean (LSCS)',
                            'V': 'Vaginal Delivery',
                            'A': 'Assisted Delivery',
                        }
                        if dt_code in dt_label_map:
                            dtype_clean = dt_label_map[dt_code]
                        elif not raw_dtype or raw_dtype.lower() in ('none', 'nan', '-', ''):
                            dtype_clean = 'Unknown'
                        else:
                            dtype_clean = raw_dtype.title()

                        for scope in ['All', b_str]:
                            delivery_type_stats[del_fy].setdefault(scope, {})
                            delivery_type_stats[del_fy][scope][dtype_clean] = delivery_type_stats[del_fy][scope].get(dtype_clean, 0) + 1

                # 2. Map patient delivery information
                if mpid_idx < len(r) and r[mpid_idx] is not None:
                    mpid = clean_str(r[mpid_idx]).split('.')[0]
                    if mpid and mpid not in ('None', 'nan', ''):
                        del_at = str(r[del_at_idx] or '').strip() if del_at_idx < len(r) else ''
                        fac_type = str(r[fac_type_idx] or '').strip() if fac_type_idx < len(r) else ''
                        fac_name = str(r[fac_name_idx] or '').strip() if fac_name_idx < len(r) else ''
                        del_date = str(r[del_date_idx] or '').strip() if del_date_idx < len(r) else ''
                        mat_death = str(r[mat_death_idx] or '').strip().lower() if mat_death_idx < len(r) else ''
                        cat = categorize_delivery_facility(fac_name, fac_type, del_at)

                        # Extract LR admission Hb and BP at admission
                        raw_hb_adm = r[hb_adm_idx] if hb_adm_idx < len(r) else None
                        lr_hb_val = None
                        if raw_hb_adm is not None and str(raw_hb_adm).strip() not in ('', 'nan', 'None'):
                            try:
                                hb_flt = float(raw_hb_adm)
                                if 0 < hb_flt <= 25:
                                    lr_hb_val = round(hb_flt, 1)
                            except:
                                pass

                        raw_bp_adm = r[bp_adm_idx] if bp_adm_idx < len(r) else None
                        bp_adm_val = str(raw_bp_adm).strip() if raw_bp_adm and str(raw_bp_adm).strip() not in ('', 'nan', 'None') else ''

                        if mpid not in delivery_map:
                            delivery_map[mpid] = []
                        delivery_map[mpid].append({
                            'del_at': del_at,
                            'fac_type': fac_type,
                            'fac_name': fac_name,
                            'del_date': del_date,
                            'dt_del': dt_del,
                            'dt_lmp': dt_lmp,
                            'del_cat': cat,
                            'del_type': str(r[del_type_idx] or '').strip() if del_type_idx < len(r) else '',
                            'mat_death': mat_death in ('yes', 'true', '1'),
                            'hb_lr': lr_hb_val,
                            'bp_adm': bp_adm_val,
                            'b': b_str,
                            'sub': str(r[sub_idx] or '').strip() if sub_idx < len(r) else '',
                            'v': str(r[vil_idx] or '').strip() if vil_idx < len(r) else ''
                        })
        except Exception as e:
            print(f"  ❌ Error loading {os.path.basename(del_path)}: {e}")
    return delivery_map, monthly_stats, delivery_type_stats

def find_matching_delivery(delivery_entries, lmp_date_val, reg_date_val=None, fy_val=None):
    """
    Match delivery with pregnancy cohort:
    A delivery only belongs to a pregnancy if:
    1) dt_del >= dt_lmp and (dt_del - dt_lmp) <= 330 days.
       If dt_del < dt_lmp, the delivery happened before this pregnancy was conceived.
    2) If LMP is missing, dt_del >= dt_reg - 60 days and (dt_del - dt_reg) <= 300 days.
    3) If both missing, match delivery fiscal year with pregnancy fiscal year.
    """
    if not delivery_entries:
        return None
    if isinstance(delivery_entries, dict):
        delivery_entries = [delivery_entries]

    dt_lmp = parse_date_to_datetime(lmp_date_val)
    dt_reg = parse_date_to_datetime(reg_date_val)

    # 1. Primary match on LMP
    if dt_lmp:
        for d in delivery_entries:
            dt_del = d.get('dt_del') or parse_date_to_datetime(d.get('del_date'))
            if dt_del:
                gap = (dt_del - dt_lmp).days
                if 0 <= gap <= 330:
                    return d
        # If dt_lmp is known, deliveries outside [0, 330] days cannot be for this pregnancy
        return None

    # 2. Match on Registration Date
    if dt_reg:
        for d in delivery_entries:
            dt_del = d.get('dt_del') or parse_date_to_datetime(d.get('del_date'))
            if dt_del:
                gap = (dt_del - dt_reg).days
                if -60 <= gap <= 300:
                    return d
        return None

    # 3. Match on Fiscal Year
    if fy_val:
        for d in delivery_entries:
            dt_del = d.get('dt_del') or parse_date_to_datetime(d.get('del_date'))
            if dt_del:
                del_fy = f"{dt_del.year}-{str(dt_del.year+1)[-2:]}" if dt_del.month >= 4 else f"{dt_del.year-1}-{str(dt_del.year)[-2:]}"
                if del_fy == fy_val:
                    return d

    return None

def categorize_delivery_facility(fac_name, fac_type, place_val):
    """Categorize delivery facility into standard dashboard categories."""
    p_lower = str(place_val or '').lower().strip()
    if 'home' in p_lower:
        return 'Home'
    if 'transit' in p_lower or 'way' in p_lower:
        return 'in transit'
    
    t_lower = str(fac_type or '').lower().strip()
    n_lower = str(fac_name or '').lower().strip()
    n_upper = str(fac_name or '').upper().strip()
    
    if 'private' in t_lower or 'private' in p_lower or 'private' in n_lower or 'pvt' in n_lower:
        return 'Private hospitals'
    if 'medical college' in t_lower or 'medical college' in n_lower or n_upper.startswith('MY ') or t_lower == 'mc':
        return 'Medical College'
    if 'district hospital' in t_lower or n_upper.startswith('DH ') or ' DH' in n_upper or 'DISTRICT HOSPITAL' in n_upper:
        return 'DH'
    if 'civil hospital' in t_lower or n_upper.startswith('CH ') or ' CH' in n_upper or 'CIVIL HOSPITAL' in n_upper:
        return 'CH'
    if 'community health' in t_lower or n_upper.startswith('CHC ') or ' CHC' in n_upper or 'COMMUNITY HEALTH' in n_upper or 'chc' in n_lower:
        return 'CHC'
    if 'primary health' in t_lower or n_upper.startswith('PHC ') or ' PHC' in n_upper or 'SHC' in n_upper or 'urban' in t_lower or 'phc' in n_lower:
        return 'PHC'
    return 'Public Facility'

def map_delivery_place(row, home_district=''):
    place = clean_str(row.get('Place of Delivery', ''))
    fac_type = clean_str(row.get('Facility Type(Govt/Pvt)', ''))
    district = clean_str(row.get('District', ''))

    if not place or place == 'nan': return 'Not Delivered'
    if 'out of state' in place: return 'Out of District'
    home_dist_lower = home_district.strip().lower() if home_district else ''
    if district and district not in ('nan', '') and home_dist_lower and home_dist_lower not in district:
        return 'Out of District'
    if 'home' in place: return 'Home'
    if any(w in place for w in ['in-transit', 'transit', 'way']): return 'On the Way'
    if 'private' in place or 'private' in fac_type: return 'Private Hospital'
    if any(w in fac_type for w in ['district hospital', 'medical college']): return 'District Hospital'
    if any(w in fac_type for w in ['civil hospital', 'sdh', 'sub-district', 'sub district']): return 'SDH'
    if any(w in fac_type for w in ['community health', 'chc']): return 'CHC'
    if any(w in fac_type for w in ['primary health', 'phc', 'sub centre', 'health post', 'urban']): return 'PHC'
    if 'hospital' in place: return 'Public Facility'
    return 'Other'

def normalize_delivery_type_code(raw_dtype):
    """Normalize raw delivery type string to compact 1-char code ('V', 'C', 'A') or None."""
    if raw_dtype is None:
        return None
    try:
        if pd.isna(raw_dtype):
            return None
    except Exception:
        pass
    s = str(raw_dtype).strip().lower()
    if not s or s in ('nan', 'none', 'nat', '-', 'unknown'):
        return None
    if 'caesarean' in s or 'cesarean' in s or 'lscs' in s:
        return 'C'
    if 'vaginal' in s or 'normal' in s:
        return 'V'
    if 'assisted' in s or 'forceps' in s or 'vacuum' in s:
        return 'A'
    return None

def clean_ogtt_facility(raw_fac):
    """Clean OGTT test facility name, returning None if empty, '-', or 'No Facility Found'."""
    if raw_fac is None or pd.isna(raw_fac):
        return None
    s = re.sub(r'\s+', ' ', str(raw_fac).strip())
    if s.lower() in ('', 'nan', 'none', '-', 'no facility found'):
        return None
    return s

def format_valid_dd_mmyyyy(val):
    """Format date via format_to_dd_mmyyyy and return it only if it is a valid DD-MM-YYYY date (else None)."""
    formatted = format_to_dd_mmyyyy(val)
    if not formatted or formatted == '-' or not re.match(r'^\d{2}-\d{2}-\d{4}$', formatted):
        return None
    return formatted

def detect_anc_column_indices(headers):
    """Detect shifted ANC Line List column indices by header name with 183-col fallbacks."""
    def find_first(pred, fallback):
        matches = [i for i, h in enumerate(headers) if h and pred(str(h))]
        return matches[0] if matches else fallback

    return {
        'del_comp_idx': find_first(lambda s: 'delivery complted' in s.lower(), 179),
        'hrp_id_idx': find_first(lambda s: 'hrp identified' in s.lower(), 181),
        'abort_idx': find_first(lambda s: 'abortion (' in s.lower(), 176),
        'abort_p_idx': find_first(lambda s: 'place of abortion' in s.lower(), 177),
        'anc_mat_death_idx': find_first(lambda s: 'maternal death' in s.lower(), 180),
        'c1_col_idx': find_first(lambda s: 'first anc check-up' in s.lower(), 153),
        'c2_col_idx': find_first(lambda s: 'second anc check-up' in s.lower(), 154),
        'c3_col_idx': find_first(lambda s: 'third anc check-up' in s.lower(), 155),
        'c4_col_idx': find_first(lambda s: 'fourth anc check-up' in s.lower(), 156),
        'ogtt1_col_idx': find_first(lambda s: s.strip().lower() == 'ogtt 1', 160),
        'ogtt1_dt_col_idx': find_first(lambda s: s.strip().lower() == 'ogtt 1 test date', 161),
        'ogtt1_fac_col_idx': find_first(lambda s: s.strip().lower() == 'ogtt 1 test facility', 162),
        'ogtt2_col_idx': find_first(lambda s: s.strip().lower() == 'ogtt 2', 164),
        'ogtt2_dt_col_idx': find_first(lambda s: s.strip().lower() == 'ogtt 2 test date', 165),
        'ogtt2_fac_col_idx': find_first(lambda s: s.strip().lower() == 'ogtt 2 test facility', 166),
    }

def extract_anc_ogtt_fields(row, col_indices):
    """Extract OGTT 1/2 values, test dates (DD-MM-YYYY), and cleaned facilities from an ANC row."""
    ogtt1_col_idx = col_indices['ogtt1_col_idx']
    ogtt1_dt_col_idx = col_indices['ogtt1_dt_col_idx']
    ogtt1_fac_col_idx = col_indices['ogtt1_fac_col_idx']
    ogtt2_col_idx = col_indices['ogtt2_col_idx']
    ogtt2_dt_col_idx = col_indices['ogtt2_dt_col_idx']
    ogtt2_fac_col_idx = col_indices['ogtt2_fac_col_idx']

    raw_ogtt1 = row[ogtt1_col_idx] if ogtt1_col_idx < len(row) else None
    raw_ogtt2 = row[ogtt2_col_idx] if ogtt2_col_idx < len(row) else None
    val_ogtt1 = None
    val_ogtt2 = None
    try:
        if raw_ogtt1 is not None and str(raw_ogtt1).strip() not in ('', 'nan', 'None', '-'):
            val_ogtt1 = float(raw_ogtt1)
    except (ValueError, TypeError):
        pass
    try:
        if raw_ogtt2 is not None and str(raw_ogtt2).strip() not in ('', 'nan', 'None', '-'):
            val_ogtt2 = float(raw_ogtt2)
    except (ValueError, TypeError):
        pass

    og1_dt = format_valid_dd_mmyyyy(row[ogtt1_dt_col_idx]) if ogtt1_dt_col_idx < len(row) else None
    og1_fac = clean_ogtt_facility(row[ogtt1_fac_col_idx]) if ogtt1_fac_col_idx < len(row) else None
    og2_dt = format_valid_dd_mmyyyy(row[ogtt2_dt_col_idx]) if ogtt2_dt_col_idx < len(row) else None
    og2_fac = clean_ogtt_facility(row[ogtt2_fac_col_idx]) if ogtt2_fac_col_idx < len(row) else None
    is_gdm_ogtt = ((val_ogtt1 is not None and val_ogtt1 >= 140) or (val_ogtt2 is not None and val_ogtt2 >= 140))

    return {
        'og1': val_ogtt1,
        'og2': val_ogtt2,
        'og1_dt': og1_dt,
        'og1_fac': og1_fac,
        'og2_dt': og2_dt,
        'og2_fac': og2_fac,
        'is_gdm': is_gdm_ogtt,
    }

def main(push_updates=True):
    print("=" * 60)
    print("    ULTRA HRP DASHBOARD — DATA PROCESSING")
    print("=" * 60)
    start_time = time.time()

    # ===================================================================
    # STEP 1: LOAD HRP LINE LIST FILES
    # ===================================================================
    print("\n[1/5] Loading HRP Line List files...")
    hrp_files = discover_excel_files(["HRP_Line_List_Report*.xlsx", "HRP_Line_List*.xlsx"], fallback_dirs=[HRP_DIR])
    print(f"  Found {len(hrp_files)} HRP file(s)")
    if not hrp_files:
        raise FileNotFoundError(
            f"No HRP Line List Excel files found in {WORKSPACE}. "
            f"Please verify files exist in FY folders (e.g. 2025-26, 2026-27) or '{HRP_DIR}'."
        )

    hrp_frames = []
    hrp_raw_counts = {}

    for fpath in hrp_files:
        fname = os.path.basename(fpath)
        folder_name = os.path.basename(os.path.dirname(os.path.abspath(fpath)))
        meta = read_file_metadata(fpath, from_row=3, to_row=4)
        fy_meta = get_fiscal_year(meta.get('from_date', ''))
        file_fy = folder_name if re.match(r'^\d{4}-\d{2}$', folder_name) else fy_meta
        print(f"  → {fname}: FY {file_fy} (meta: {meta.get('from_date','')} to {meta.get('to_date','')})")
        df = load_excel_fast(fpath, skip_rows=7)
        # Assign fiscal year dynamically per record based on PW Registration Date (or LMP Date)
        reg_col = 'PW Registration Date' if 'PW Registration Date' in df.columns else None
        lmp_col = 'LMP Date' if 'LMP Date' in df.columns else None

        def extract_row_fy(row):
            dt = row.get(reg_col) if reg_col else None
            if dt is None or pd.isna(dt) or str(dt).strip() in ('', '-', 'nan', 'None', 'NaT'):
                dt = row.get(lmp_col) if lmp_col else None
            if dt is None or pd.isna(dt) or str(dt).strip() in ('', '-', 'nan', 'None', 'NaT'):
                return file_fy
            return get_fiscal_year(dt, default=file_fy)

        df['Year'] = df.apply(extract_row_fy, axis=1)
        df['SourceFile'] = fname
        hrp_frames.append(df)

    df_hrp = pd.concat(hrp_frames, ignore_index=True)

    # Auto-detect District & Blocks from Excel data
    district_name = "District"
    if 'District Name' in df_hrp.columns:
        valid_districts = df_hrp['District Name'].dropna().astype(str).str.strip()
        valid_districts = valid_districts[~valid_districts.str.lower().isin(['', 'nan', 'none', 'unknown'])]
        if not valid_districts.empty:
            district_name = valid_districts.value_counts().idxmax().title()

    blocks_list = []
    if 'Health Block Name' in df_hrp.columns:
        valid_blocks = df_hrp['Health Block Name'].dropna().astype(str).str.strip()
        valid_blocks = valid_blocks[~valid_blocks.str.lower().isin(['', 'nan', 'none', 'unknown'])]
        blocks_list = sorted(valid_blocks.str.title().unique().tolist())

    print(f"  Auto-detected District: {district_name} | Blocks ({len(blocks_list)}): {blocks_list}")

    # Recalculate raw counts per fiscal year
    for fy_val, count in df_hrp['Year'].value_counts().items():
        hrp_raw_counts[str(fy_val)] = int(count)
    print(f"  Total HRP records loaded: {len(df_hrp)} | Counts by Year: {hrp_raw_counts}")

    # ===================================================================
    # STEP 2: CLASSIFY 6 RISK FACTORS
    # ===================================================================
    print("\n[2/5] Classifying risk factors...")

    # Severe Anemia — Col AH
    df_hrp['is_severe_anemia'] = df_hrp['If severe anemia (Yes/No)'].astype(str).str.strip().str.lower() == 'yes'
    # Moderate Anemia — Col AG (Requirement 2)
    df_hrp['is_moderate_anemia'] = df_hrp['If moderate anemia (Yes/No)'].astype(str).str.strip().str.lower() == 'yes'
    # PIH — Col AQ
    df_hrp['is_pih'] = df_hrp['Identified with PIH (Yes/No)'].astype(str).str.strip().str.lower() == 'yes'
    # Previous LSCS — Col AD
    df_hrp['is_lscs'] = df_hrp['Previous LSCS'].astype(str).str.strip().str.lower() == 'yes'
    # Sickle Cell Disease — Col W
    sickle_cols = [c for c in df_hrp.columns if 'sickle cell test' in c.lower()]
    if sickle_cols:
        df_hrp['is_sickle'] = df_hrp[sickle_cols[0]].fillna('').astype(str).str.lower().apply(
            lambda x: ('disease' in x or 'sickle beta' in x) and 'trait' not in x)
    else:
        df_hrp['is_sickle'] = False
    # Teenage Pregnancy — Col Q: Age <= 17
    df_hrp['age_numeric'] = pd.to_numeric(df_hrp['Age'], errors='coerce')
    df_hrp['is_teenage'] = (df_hrp['age_numeric'] > 0) & (df_hrp['age_numeric'] <= 17)
    # Complications in Last Pregnancy (Bad Obstetric History) — Col AC
    # Marked Yes only if previous neonatal death or stillbirth complication from Col AC
    if 'Last Pregnancy Complications' in df_hrp.columns:
        df_hrp['is_boh'] = df_hrp['Last Pregnancy Complications'].fillna('').astype(str).str.lower().apply(
            lambda x: ('neonate death' in x or 'neonatal death' in x or 'stillbirth' in x or 'still birth' in x)
        )
    else:
        df_hrp['is_boh'] = False

    # Twin / Multiple Pregnancy — Col 29
    twin_col = next((c for c in df_hrp.columns if str(c).strip().lower() == 'twin / multiple pregnancy'), None)
    if twin_col:
        df_hrp['is_twin'] = df_hrp[twin_col].astype(str).str.strip().str.lower() == 'yes'
    else:
        df_hrp['is_twin'] = False

    # GDM — Col AS:
    # Keep only those GDM which are associated with other 6 risk factors OR documented on treatment in Col AT, Col AX (On MNT), Col AY (On Metformin), or Col AZ (On Insulin)
    df_hrp['is_gdm_raw'] = df_hrp['GDM Positive'].astype(str).str.strip().str.lower() == 'yes'
    df_hrp['gdm_mgmt_at'] = df_hrp['GDM Mangement'].astype(str).str.strip().str.lower() == 'yes'
    df_hrp['gdm_mnt'] = df_hrp['On MNT'].astype(str).str.strip().str.lower() == 'yes' if 'On MNT' in df_hrp.columns else False
    df_hrp['gdm_metformin'] = df_hrp['On Metformin'].astype(str).str.strip().str.lower() == 'yes' if 'On Metformin' in df_hrp.columns else False
    df_hrp['gdm_insulin'] = df_hrp['On Insulin'].astype(str).str.strip().str.lower() == 'yes' if 'On Insulin' in df_hrp.columns else False

    df_hrp['gdm_on_treatment'] = df_hrp['gdm_mgmt_at'] | df_hrp['gdm_mnt'] | df_hrp['gdm_metformin'] | df_hrp['gdm_insulin']
    df_hrp['has_other_6'] = (
        df_hrp['is_severe_anemia'] | df_hrp['is_pih'] | df_hrp['is_lscs'] |
        df_hrp['is_sickle'] | df_hrp['is_teenage'] | df_hrp['is_boh']
    )
    df_hrp['is_gdm'] = df_hrp['is_gdm_raw'] & (df_hrp['has_other_6'] | df_hrp['gdm_on_treatment'])

    # Maternal death in HRP (Cols BR, BS, BT, BU)
    mat_cols = [c for c in ['Maternal Death Date', 'Place of Maternal Death', 'Direct Cause of Maternal Death', 'Indirect Cause of Maternal Death'] if c in df_hrp.columns]
    df_hrp['is_mat_death'] = False
    for mc in mat_cols:
        df_hrp['is_mat_death'] = df_hrp['is_mat_death'] | (~df_hrp[mc].isna() & ~df_hrp[mc].astype(str).str.strip().str.lower().isin(['', 'nan', 'none', 'nat', '-']))

    df_hrp['is_uhrp_severe'] = (
        df_hrp['is_severe_anemia'] | df_hrp['is_pih'] | df_hrp['is_gdm'] |
        df_hrp['is_lscs'] | df_hrp['is_sickle'] | df_hrp['is_teenage'] | df_hrp['is_boh'] |
        df_hrp['is_twin'] | df_hrp['is_mat_death']
    )
    df_hrp['has_any_risk'] = df_hrp['is_uhrp_severe'] | df_hrp['is_moderate_anemia']

    # De-duplicate by (Year, MP ID)
    df_hrp['MP_ID_clean'] = df_hrp['MP ID'].astype(str).str.strip().str.split('.').str[0]
    df_hrp.loc[df_hrp['MP_ID_clean'].isin([None, '', 'nan', 'None']), 'MP_ID_clean'] = \
        'TEMP_' + df_hrp.loc[df_hrp['MP_ID_clean'].isin([None, '', 'nan', 'None']), 'S.No'].astype(str)

    df_unique = df_hrp.drop_duplicates(subset=['Year', 'MP_ID_clean']).copy()
    # Retain all HRP line list patients so zero high-risk cases are omitted
    df_risk = df_unique.copy()

    print(f"  Unique HRP patients: {len(df_unique)}")
    print(f"  Total High Risk cohort: {len(df_risk)}")
    print(f"  UHRP cohort (7 severe risk factors): {df_risk['is_uhrp_severe'].sum()}")
    for label, col in [('Severe Anemia','is_severe_anemia'),('Moderate Anemia','is_moderate_anemia'),
                        ('PIH','is_pih'),('GDM','is_gdm'),('Previous LSCS','is_lscs'),
                        ('Sickle Cell','is_sickle'),('Teenage ≤17','is_teenage'),
                        ('Complication Last Preg','is_boh'),('Twin / Multiple Pregnancy','is_twin')]:
        print(f"    {label}: {df_risk[col].sum()}")

    # ===================================================================
    # STEP 3: MAP DELIVERY PLACES & MONTHS
    # ===================================================================
    print("\n[3/5] Mapping delivery places...")
    df_risk['delivery_place'] = df_risk.apply(lambda r: map_delivery_place(r, home_district=district_name), axis=1)
    df_risk['reg_date'] = pd.to_datetime(df_risk['PW Registration Date'], errors='coerce')
    df_risk['reg_month'] = df_risk['reg_date'].dt.to_period('M').astype(str).replace('NaT', 'Unknown')
    df_risk['is_delivered'] = df_risk['delivery_place'] != 'Not Delivered'
    df_risk['block'] = df_risk['Health Block Name'].astype(str).str.strip().str.title()

    print("  Delivery place distribution:")
    print(df_risk['delivery_place'].value_counts().to_string())

    # ===================================================================
    # STEP 4: LOAD DELIVERY LINE LIST & ANC DENOMINATOR
    # ===================================================================
    print("\n[4/5] Loading Delivery Line List & ANC files...")
    delivery_lookup, monthly_delivery_stats, delivery_type_stats = load_delivery_linelist(DELIVERY_DIR)
    sub_to_phc_map, village_to_loc_map, anm_map, cho_map, shc_master = load_location_hierarchy(LOCATION_DIR)

    # Canonical block lookups from master SHC hierarchy (corrects block typos in raw exports, e.g. SHC Banswa/PHC Bangerda -> Barwaha)
    from collections import defaultdict
    _phc_blocks_map = defaultdict(set)
    _sub_locs_map = defaultdict(set)
    for m in shc_master:
        _phc_blocks_map[m['phc'].lower()].add(m['b'])
        _sub_locs_map[m['sub'].lower()].add((m['b'], m['phc'], m['sub']))
    canonical_phc_to_block = {k: next(iter(v)) for k, v in _phc_blocks_map.items() if len(v) == 1}
    canonical_sub_to_loc = {k: next(iter(v)) for k, v in _sub_locs_map.items() if len(v) == 1}

    def resolve_canonical_block(b_val, phc_val, sub_val):
        p_low = str(phc_val or '').strip().lower()
        if p_low in canonical_phc_to_block:
            return canonical_phc_to_block[p_low]
        s_low = str(sub_val or '').strip().lower()
        if s_low in canonical_sub_to_loc:
            return canonical_sub_to_loc[s_low][0]
        return b_val

    anc_files = discover_excel_files(["ANC_Line_list_Report*.xlsx", "ANC_Line_List*.xlsx", "*ANC_Line_list*"], fallback_dirs=[ANC_DIR])
    print(f"  Found {len(anc_files)} ANC file(s)")
    if not anc_files:
        raise FileNotFoundError(
            f"No ANC Line List Excel files found in {WORKSPACE}. "
            f"Please verify files exist in FY folders (e.g. 2025-26, 2026-27) or '{ANC_DIR}'."
        )

    anc_counts = {}
    anc_visit_lookup = {}
    anc_records = []
    anc_ogtt_lookup = {}
    uhrp_mpids = set(df_risk['MP_ID_clean'].dropna())

    for fpath in anc_files:
        fname = os.path.basename(fpath)
        folder_name = os.path.basename(os.path.dirname(os.path.abspath(fpath)))
        meta = read_file_metadata(fpath, from_row=4, to_row=5)
        fy_meta = get_fiscal_year(meta.get('from_date', ''))
        file_fy = folder_name if re.match(r'^\d{4}-\d{2}$', folder_name) else fy_meta
        print(f"  → {fname}: FY {file_fy}")

        wb = openpyxl.load_workbook(fpath, read_only=True, data_only=True)
        sheet = wb[wb.sheetnames[0]]
        rows_iter = sheet.iter_rows(values_only=True)
        for _ in range(8):
            next(rows_iter)
        headers = [c for c in next(rows_iter)]

        mpid_idx = headers.index('MP ID') if 'MP ID' in headers else 9
        date_indices = [idx for idx, h in enumerate(headers) if h and str(h).strip() == 'ANC Visit Date']
        hb_indices = [idx for idx, h in enumerate(headers) if h and str(h).strip() == 'Hb']
        bp_indices = [idx for idx, h in enumerate(headers) if h and 'BP (Systolic/Diastolic)' in str(h)]
        alb_indices = [idx for idx, h in enumerate(headers) if h and 'urine albumin' in str(h).lower()]
        mo_indices = [idx for idx, h in enumerate(headers) if h and 'conducted by' in str(h).lower()]

        pw_name_idx = headers.index('Name of Pregnant Woman') if 'Name of Pregnant Woman' in headers else 8
        husb_idx = headers.index('Husband  Name') if 'Husband  Name' in headers else (headers.index('Husband Name') if 'Husband Name' in headers else 10)
        block_idx = headers.index('Health Block Name') if 'Health Block Name' in headers else 2
        sub_idx = headers.index('Health Sub Centre Name') if 'Health Sub Centre Name' in headers else 3
        vil_idx = headers.index('Village Name') if 'Village Name' in headers else 4
        lmp_idx = headers.index('LMP Date') if 'LMP Date' in headers else 11
        edd_idx = headers.index('EDD Date') if 'EDD Date' in headers else 12
        reg_date_indices = [i for i, h in enumerate(headers) if h and 'registration' in str(h).lower()]
        reg_date_idx = reg_date_indices[0] if reg_date_indices else 13
        age_idx = headers.index('Age') if 'Age' in headers else 14
        mob_idx = headers.index('Mobile Number') if 'Mobile Number' in headers else 15
        
        anc_col_indices = detect_anc_column_indices(headers)
        del_comp_idx = anc_col_indices['del_comp_idx']
        hrp_id_idx = anc_col_indices['hrp_id_idx']
        abort_idx = anc_col_indices['abort_idx']
        abort_p_idx = anc_col_indices['abort_p_idx']
        anc_mat_death_idx = anc_col_indices['anc_mat_death_idx']
        c1_col_idx = anc_col_indices['c1_col_idx']
        c2_col_idx = anc_col_indices['c2_col_idx']
        c3_col_idx = anc_col_indices['c3_col_idx']
        c4_col_idx = anc_col_indices['c4_col_idx']

        count_indexed = 0
        total_anc_mpids_by_year = {}

        for row in rows_iter:
            if mpid_idx < len(row) and row[mpid_idx] is not None:
                mpid = str(row[mpid_idx]).strip().split('.')[0]
                if mpid and mpid not in ('None', 'nan', ''):
                    raw_reg_date = row[reg_date_idx] if reg_date_idx < len(row) else None
                    raw_lmp_date = row[lmp_idx] if lmp_idx < len(row) else None
                    fy_row = get_fiscal_year(raw_reg_date or raw_lmp_date, default=file_fy)
                    if fy_row not in total_anc_mpids_by_year:
                        total_anc_mpids_by_year[fy_row] = set()
                    total_anc_mpids_by_year[fy_row].add(mpid)
                    
                    # Extract ANC Line List Record
                    raw_del_flag = (del_comp_idx < len(row) and str(row[del_comp_idx] or '').strip().lower() == 'yes')
                    is_hrp_anc = 1 if (hrp_id_idx < len(row) and str(row[hrp_id_idx] or '').strip().lower() == 'yes') else 0
                    lmp_val = format_to_dd_mmyyyy(raw_lmp_date)
                    reg_val = format_to_dd_mmyyyy(raw_reg_date)
                    edd_val = format_to_dd_mmyyyy(row[edd_idx] if edd_idx < len(row) else None)
                    age_str = str(row[age_idx] if age_idx < len(row) and row[age_idx] is not None else '-').split('.')[0].strip()
                    mob_str = clean_mobile(row[mob_idx]) if mob_idx < len(row) else ''
                    raw_anc_mat = str(row[anc_mat_death_idx] or '').strip().lower() if anc_mat_death_idx < len(row) else ''
                    anc_mat_val = 'Yes' if raw_anc_mat == 'yes' else 'No'
                    
                    # Abortion check (Cols FQ & FR)
                    raw_abort = str(row[abort_idx] or '').strip() if abort_idx < len(row) else ''
                    raw_abort_p = str(row[abort_p_idx] or '').strip() if abort_p_idx < len(row) else ''
                    is_abortion = (raw_abort.lower() in ('induced', 'spontaneous'))
                    
                    if is_abortion:
                        del_anc_status = 2 # 2 = Abortion
                        deliv_place_anc = f"Abortion ({raw_abort}{f' - {raw_abort_p}' if raw_abort_p else ''})"
                        del_cat_anc = 'Abortion'
                    elif raw_del_flag:
                        del_anc_status = 1
                        deliv_place_anc = 'Public Facility'
                        del_cat_anc = 'Public Facility'
                    else:
                        del_anc_status = 0
                        deliv_place_anc = 'Pregnant'
                        del_cat_anc = 'Not Delivered'

                    # Map PHC from Location Hierarchy
                    b_str = str(row[block_idx] or 'Unknown').strip().title() if block_idx < len(row) else 'Unknown'
                    sub_str = str(row[sub_idx] or 'Unknown').strip().title() if sub_idx < len(row) else 'Unknown'
                    vil_str = str(row[vil_idx] or 'Unknown').strip().title() if vil_idx < len(row) else 'Unknown'
                    b_lower = b_str.lower()
                    sub_lower = sub_str.lower()
                    mapped_phc = sub_to_phc_map.get((b_lower, sub_lower)) or sub_to_phc_map.get(sub_lower)
                    if not mapped_phc:
                        c_sub = sub_lower.replace('shc ', '').replace('sc ', '').replace('shc', '').strip()
                        mapped_phc = sub_to_phc_map.get((b_lower, c_sub)) or sub_to_phc_map.get(c_sub)
                    if not mapped_phc and vil_str not in ('Unknown', 'N/A', '', 'Nan', 'None'):
                        cv = clean_v_key(vil_str)
                        v_res = village_to_loc_map.get((b_lower, cv)) or village_to_loc_map.get(cv)
                        if v_res and v_res[0]:
                            mapped_phc = v_res[0]
                            if sub_str in ('Unknown', 'N/A', '') and v_res[1]:
                                sub_str = v_res[1]
                    phc_str = mapped_phc if mapped_phc else 'Unknown'
                    b_str = resolve_canonical_block(b_str, phc_str, sub_str)

                    date_list = []
                    for idx in date_indices:
                        val = row[idx] if idx < len(row) else None
                        date_list.append(format_to_dd_mmyyyy(val) if val is not None else None)

                    hb_list = []
                    for idx in hb_indices:
                        val = row[idx] if idx < len(row) else None
                        if val is not None and str(val).strip() not in ('', 'nan', 'None'):
                            try:
                                hb_list.append(round(float(val), 1))
                            except:
                                hb_list.append(None)
                        else:
                            hb_list.append(None)

                    bp_list = []
                    for idx in bp_indices:
                        val = row[idx] if idx < len(row) else None
                        if val is not None and str(val).strip() not in ('', 'nan', 'None'):
                            bp_list.append(str(val).strip())
                        else:
                            bp_list.append(None)

                    alb_list = []
                    for idx in alb_indices:
                        val = row[idx] if idx < len(row) else None
                        if val is not None and str(val).strip() not in ('', 'nan', 'None', 'Select'):
                            alb_list.append(str(val).strip())
                        else:
                            alb_list.append(None)

                    mo_list = []
                    for idx in mo_indices:
                        val = row[idx] if idx < len(row) else None
                        mo_list.append(clean_mo_str(val))

                    mo_done = 1 if (any(is_mo_str(x) for x in mo_list) or any(is_mo_str(row[idx]) for idx in mo_indices if idx < len(row))) else 0
                    anm_n_anc, anm_p_anc, cho_n_anc, cho_p_anc = get_hr_contacts(b_str, sub_str, str(row[vil_idx] or '').strip() if vil_idx < len(row) else '', anm_map, cho_map, village_to_loc_map)

                    # 4 ANC Checkup: Official Anmol indicator flags (Cols 153-156) combined with visit dates
                    raw_c1 = (str(row[c1_col_idx]).strip().lower() == 'yes') if c1_col_idx < len(row) else False
                    raw_c2 = (str(row[c2_col_idx]).strip().lower() == 'yes') if c2_col_idx < len(row) else False
                    raw_c3 = (str(row[c3_col_idx]).strip().lower() == 'yes') if c3_col_idx < len(row) else False
                    raw_c4 = (str(row[c4_col_idx]).strip().lower() == 'yes') if c4_col_idx < len(row) else False

                    c1_done = 1 if raw_c1 else 0
                    c2_done = 1 if raw_c2 else 0
                    c3_done = 1 if raw_c3 else 0
                    c4_done = 1 if raw_c4 else 0

                    dt_lmp = parse_date_to_datetime(raw_lmp_date)
                    if dt_lmp:
                        for raw_vd in date_list:
                            dt_vd = parse_date_to_datetime(raw_vd)
                            if dt_vd:
                                diff_days = (dt_vd - dt_lmp).days
                                if diff_days >= 0:
                                    ga_weeks = diff_days / 7.0
                                    if ga_weeks <= 12.0:
                                        c1_done = 1
                                    elif 12.0 < ga_weeks <= 26.0:
                                        c2_done = 1
                                    elif 26.0 < ga_weeks <= 34.0:
                                        c3_done = 1
                                    elif ga_weeks > 34.0:
                                        c4_done = 1
                    all4_done = 1 if (c1_done and c2_done and c3_done and c4_done) else 0

                    # OGTT 1 (Col 160-162) & OGTT 2 (Col 164-166) - GDM positive if either >= 140 mg/dL
                    og_extracted = extract_anc_ogtt_fields(row, anc_col_indices)
                    val_ogtt1 = og_extracted['og1']
                    val_ogtt2 = og_extracted['og2']
                    og1_dt = og_extracted['og1_dt']
                    og1_fac = og_extracted['og1_fac']
                    og2_dt = og_extracted['og2_dt']
                    og2_fac = og_extracted['og2_fac']
                    is_gdm_ogtt = og_extracted['is_gdm']
                    if is_gdm_ogtt or val_ogtt1 is not None or val_ogtt2 is not None or og1_dt or og1_fac or og2_dt or og2_fac or mpid in anc_ogtt_lookup:
                        prev_og = anc_ogtt_lookup.get(mpid, {})
                        anc_ogtt_lookup[mpid] = {
                            'og1': round(val_ogtt1, 1) if val_ogtt1 is not None else prev_og.get('og1'),
                            'og2': round(val_ogtt2, 1) if val_ogtt2 is not None else prev_og.get('og2'),
                            'og1_dt': og1_dt if og1_dt is not None else prev_og.get('og1_dt'),
                            'og1_fac': og1_fac if og1_fac is not None else prev_og.get('og1_fac'),
                            'og2_dt': og2_dt if og2_dt is not None else prev_og.get('og2_dt'),
                            'og2_fac': og2_fac if og2_fac is not None else prev_og.get('og2_fac'),
                            'is_gdm': is_gdm_ogtt or prev_og.get('is_gdm', False)
                        }

                    anc_rec_item = {
                        'id': mpid,
                        'n': str(row[pw_name_idx] or 'N/A').strip().title() if pw_name_idx < len(row) else 'N/A',
                        'h': str(row[husb_idx] or 'N/A').strip().title() if husb_idx < len(row) else 'N/A',
                        'b': b_str,
                        'sub': sub_str,
                        'v': str(row[vil_idx] or 'Unknown').strip().title() if vil_idx < len(row) else 'Unknown',
                        'lmp': lmp_val,
                        'reg': reg_val,
                        'edd': edd_val,
                        'a': age_str if age_str not in ('nan', 'None', '', 'NaT') else '-',
                        'p': mob_str if mob_str else 'N/A',
                        'del': del_anc_status,
                        'is_abortion': 1 if is_abortion else 0,
                        'd': deliv_place_anc,
                        'del_cat': del_cat_anc,
                        'del_date': '-',
                        'hrp': 1 if (is_hrp_anc or is_gdm_ogtt) else 0,
                        'phc': phc_str,
                        'y': fy_row,
                        'mat': anc_mat_val,
                        'v_dates': trim_trailing_none(date_list),
                        'hb_v': trim_trailing_none(hb_list),
                        'bp_v': trim_trailing_none(bp_list),
                        'alb_v': trim_trailing_none(alb_list),
                        'mo_v': trim_trailing_none(mo_list),
                        'mo_done': mo_done,
                        'c1': c1_done,
                        'c2': c2_done,
                        'c3': c3_done,
                        'c4': c4_done,
                        'all4': all4_done,
                        'anm_n': anm_n_anc,
                        'anm_p': anm_p_anc,
                        'cho_n': cho_n_anc,
                        'cho_p': cho_p_anc
                    }
                    if is_gdm_ogtt:
                        anc_rec_item['gd'] = 1
                        anc_rec_item['uhrp'] = 1
                    if val_ogtt1 is not None:
                        anc_rec_item['og1'] = int(val_ogtt1) if val_ogtt1.is_integer() else round(val_ogtt1, 1)
                    if val_ogtt2 is not None:
                        anc_rec_item['og2'] = int(val_ogtt2) if val_ogtt2.is_integer() else round(val_ogtt2, 1)
                    if og1_dt: anc_rec_item['og1_dt'] = og1_dt
                    if og1_fac: anc_rec_item['og1_fac'] = og1_fac
                    if og2_dt: anc_rec_item['og2_dt'] = og2_dt
                    if og2_fac: anc_rec_item['og2_fac'] = og2_fac
                    anc_records.append(anc_rec_item)

                    if mpid in uhrp_mpids:
                        if mpid not in anc_visit_lookup:
                            anc_visit_lookup[mpid] = {'dates': date_list, 'hb': hb_list, 'bp': bp_list, 'alb': alb_list, 'mo': mo_list, 'mat': anc_mat_val}
                            count_indexed += 1
                        else:
                            existing = anc_visit_lookup[mpid]
                            if anc_mat_val == 'Yes':
                                existing['mat'] = 'Yes'
                            if 'alb' not in existing:
                                existing['alb'] = [None] * 12
                            if 'mo' not in existing:
                                existing['mo'] = [None] * 12
                            for vi in range(12):
                                if vi < len(date_list) and date_list[vi] is not None:
                                    existing['dates'][vi] = date_list[vi]
                                if vi < len(hb_list) and hb_list[vi] is not None:
                                    existing['hb'][vi] = hb_list[vi]
                                if vi < len(bp_list) and bp_list[vi] is not None:
                                    existing['bp'][vi] = bp_list[vi]
                                if vi < len(alb_list) and alb_list[vi] is not None:
                                    existing['alb'][vi] = alb_list[vi]
                                if vi < len(mo_list) and mo_list[vi] is not None:
                                    existing['mo'][vi] = mo_list[vi]

        wb.close()
        for y_key, mp_set in total_anc_mpids_by_year.items():
            anc_counts[y_key] = anc_counts.get(y_key, 0) + len(mp_set)
        total_unique_anc = sum(len(s) for s in total_anc_mpids_by_year.values())
        print(f"    Unique ANC registrations: {total_unique_anc} across FYs {list(total_anc_mpids_by_year.keys())} | ANC linelist rows: {len(anc_records)} | UHRP visit trends indexed: {count_indexed}")

    # ===================================================================
    # STEP 5: PREPARE FINAL PATIENTS LIST
    # ===================================================================
    print("\n[5/5] Processing HRP patient records with delivery and LR admission Hb...")
    bt_date_col = next((c for c in df_risk.columns if str(c).strip().lower() == 'blood transfusion date'), None)
    fcm_date_col = next((c for c in df_risk.columns if str(c).strip().lower() == 'inj fcm date'), None)
    hrp_del_type_col = next((c for c in df_risk.columns if str(c).strip().lower() == 'type of delivery'), None)
    patients_list = []
    for _, row in df_risk.iterrows():
        mpid_key = row['MP_ID_clean']
        og_info = anc_ogtt_lookup.get(mpid_key, {})
        ogtt_is_gdm = og_info.get('is_gdm', False)
        is_gdm_final = 1 if (row['is_gdm'] or ogtt_is_gdm) else 0

        factors = []
        if row['is_severe_anemia']: factors.append('Severe Anemia')
        if row['is_moderate_anemia']: factors.append('Moderate Anemia')
        if row['is_pih']: factors.append('PIH')
        if is_gdm_final: factors.append('GDM')
        if row['is_lscs']: factors.append('Previous LSCS')
        if row['is_sickle']: factors.append('Sickle Cell')
        if row['is_teenage']: factors.append('Teenage Pregnancy')
        if row['is_boh']: factors.append('Complication in Last Pregnancy')
        if row['is_twin']: factors.append('Twin / Multiple Pregnancy')

        # Additional HRP clinical risk tags
        sickle_raw = str(row.get('Result of sickle cell test (1. Trait 2. Disease  3. Thalassemia 4. Sickle beta Thalassemia 5.Negative 6. Not done)', '')).strip().lower()
        if 'trait' in sickle_raw:
            factors.append('Sickle Trait')

        bg_raw = str(row.get('Blood Group Name', '')).strip()
        if '-ve' in bg_raw.lower() or 'negative' in bg_raw.lower():
            factors.append(f'Rh Negative ({bg_raw})')

        try:
            parity_val = int(float(row.get('Parity', 0)))
            if parity_val >= 3:
                factors.append(f'High Parity (P{parity_val})')
        except:
            pass

        try:
            ht_val = float(row.get('Height', 0))
            if 0 < ht_val < 145:
                factors.append(f'Short Stature ({int(ht_val)}cm)')
        except:
            pass

        try:
            bmi_raw = row.get('BMI\t') if 'BMI\t' in row else row.get('BMI')
            if bmi_raw is not None and not pd.isna(bmi_raw):
                bmi_val = float(bmi_raw)
                if 0 < bmi_val < 18.5:
                    factors.append(f'Low BMI ({bmi_val:.1f})')
                elif bmi_val >= 30:
                    factors.append(f'Obesity (BMI {bmi_val:.1f})')
        except:
            pass

        try:
            age_raw = row.get('Age')
            if age_raw is not None and not pd.isna(age_raw):
                age_val_num = float(age_raw)
                if age_val_num >= 35:
                    factors.append(f'Advanced Age ({int(age_val_num)}y)')
        except:
            pass

        hiv_raw = str(row.get('HIV Screening Test (1. Refer to ICTC 2. Non Reactive 3. Not done)', '')).strip().lower()
        if 'refer' in hiv_raw or 'ictc' in hiv_raw:
            factors.append('HIV Screen (Refer to ICTC)')
        elif 'reactive' in hiv_raw and 'non' not in hiv_raw:
            factors.append('HIV Reactive')

        past_ill = clean_str(row.get('Past Illness History', ''))
        if past_ill and past_ill.lower() not in ('no', 'nan', 'none', '-'):
            factors.append(f'Past Illness: {past_ill.title()}')

        if not factors:
            factors.append('High Risk Pregnancy')

        husband_name = clean_str(row.get('Husband  Name', '')) or clean_str(row.get('Husband Name', ''))
        mobile_num = clean_mobile(row.get('Mobile Number', ''))
        age_val = str(row.get('Age', '')).strip()
        if age_val in ('nan', 'None', '', 'NaT'):
            age_val = '-'

        phc_name = str(row.get('Health Facility Name', 'N/A')).strip().title()
        subcenter_name = str(row.get('Health Sub Centre Name', 'N/A')).strip().title()
        village_name = str(row.get('Village Name', 'N/A')).strip().title()
        b_lower = str(row.get('block', '')).strip().lower()

        if phc_name in ('N/A', 'Nan', 'None', '', 'Unknown'):
            sub_lower = subcenter_name.lower()
            mapped_phc = sub_to_phc_map.get((b_lower, sub_lower)) or sub_to_phc_map.get(sub_lower)
            if not mapped_phc:
                c_sub = sub_lower.replace('shc ', '').replace('sc ', '').replace('shc', '').strip()
                mapped_phc = sub_to_phc_map.get((b_lower, c_sub)) or sub_to_phc_map.get(c_sub)
            if not mapped_phc and village_name not in ('Unknown', 'N/A', '', 'Nan', 'None'):
                cv = clean_v_key(village_name)
                v_res = village_to_loc_map.get((b_lower, cv)) or village_to_loc_map.get(cv)
                if v_res and v_res[0]:
                    mapped_phc = v_res[0]
            if mapped_phc:
                phc_name = mapped_phc

        resolved_block = resolve_canonical_block(row.get('block', ''), phc_name, subcenter_name)
        
        lmp_date = format_to_dd_mmyyyy(row.get('LMP Date'))
        edd_date = format_to_dd_mmyyyy(row.get('EDD Date'))
        del_date = format_to_dd_mmyyyy(row.get('Date of Delivery'))

        mat_death_date = str(row.get('Maternal Death Date', '')).strip()
        mat_death_place = str(row.get('Place of Maternal Death', '')).strip()
        mat_death_dir = str(row.get('Direct Cause of Maternal Death', '')).strip()
        mat_death_indir = str(row.get('Indirect Cause of Maternal Death', '')).strip()
        if mat_death_place in ('nan', 'None', 'NaT'): mat_death_place = ''
        if mat_death_dir in ('nan', 'None', 'NaT'): mat_death_dir = ''
        if mat_death_indir in ('nan', 'None', 'NaT'): mat_death_indir = ''

        has_hrp_mat_death = any(x not in ('nan', 'None', '', 'NaT', '-') for x in [mat_death_date, mat_death_place, mat_death_dir, mat_death_indir])
        if has_hrp_mat_death:
            date_part = format_to_dd_mmyyyy(mat_death_date) if mat_death_date and mat_death_date not in ('nan', 'None', '', 'NaT') else ''
            mat_info = f"Yes ({date_part})" if date_part else "Yes"
        else:
            mat_info = "No"

        mpid_key = row['MP_ID_clean']
        anc_trends = anc_visit_lookup.get(mpid_key, {})
        hb_v = anc_trends.get('hb', [])
        bp_v = anc_trends.get('bp', [])
        v_dates = anc_trends.get('dates', [])
        alb_v = anc_trends.get('alb', [])
        mo_v = anc_trends.get('mo', [])

        mo_done = 1 if any(is_mo_str(x) for x in mo_v) else 0

        # Strict Pre-eclampsia definition: BP >= 140/90 (or PIH) AND Urine Albumin >= +2
        has_alb2 = any(a and any(p in str(a).lower() for p in ['+2', '+3', '+4', '++', '+++', '++++']) for a in alb_v)
        has_high_bp = row['is_pih']
        for b in bp_v:
            if b and '/' in str(b):
                try:
                    parts = str(b).split('/')
                    s_bp = float(parts[0])
                    d_bp = float(parts[1])
                    if s_bp >= 140 or d_bp >= 90:
                        has_high_bp = True
                        break
                except:
                    pass
        is_preeclampsia = 1 if (has_alb2 and has_high_bp) else 0

        mpid_key = row['MP_ID_clean']
        del_info = find_matching_delivery(delivery_lookup.get(mpid_key, []), row.get('LMP Date'), row.get('PW Registration Date'), row.get('Year'))
        if del_info and del_info.get('mat_death'):
            if mat_info == 'No':
                mat_info = 'Yes'
        if anc_trends.get('mat') == 'Yes':
            if mat_info == 'No':
                mat_info = 'Yes'

        # Column AB / BK: HB on LR admission (Delivery Line List Col AB preferred)
        lr_hb_val = del_info.get('hb_lr') if del_info else None
        if lr_hb_val is None:
            raw_lr_hb = row.get('HB on LR admission')
            if raw_lr_hb is not None and not pd.isna(raw_lr_hb):
                try:
                    val = float(raw_lr_hb)
                    if not np.isnan(val) and val > 0:
                        lr_hb_val = round(val, 1)
                except (ValueError, TypeError):
                    pass

        # Column U: BP At Admission (From Delivery Line List Col U)
        bp_adm_val = del_info.get('bp_adm', '') if del_info else ''

        reg_date_str = format_to_dd_mmyyyy(row.get('PW Registration Date'))

        # Anemia Management: Iron Sucrose doses 1-5, BT units, Inj FCM
        is_doses = []
        for d_idx in range(1, 6):
            d_raw = None
            for cand in [
                f'Iron sucrose dose {d_idx} (Date)',
                f'Iron Sucrose dose {d_idx} (Date)',
                f'Iron Sucrose Dose {d_idx} (Date)',
                f'Iron Sucrose {d_idx}st Dose Date',
                f'Iron Sucrose {d_idx}nd Dose Date',
                f'Iron Sucrose {d_idx}rd Dose Date',
                f'Iron Sucrose {d_idx}th Dose Date'
            ]:
                if cand in row and pd.notna(row.get(cand)):
                    cand_v = str(row.get(cand)).strip()
                    if cand_v not in ('', 'nan', 'None', 'NaT', '-'):
                        d_raw = cand_v
                        break
            d_formatted = format_to_dd_mmyyyy(d_raw)
            if d_formatted and d_formatted != '-':
                is_doses.append(d_formatted)

        bt_units_val = row.get('Number of Blood transfusion units (If BT Given Only)')
        bt_val = 'No'
        try:
            if pd.notna(bt_units_val) and bt_units_val is not None:
                flt_bt = float(bt_units_val)
                if flt_bt > 0:
                    bt_val = f"{int(flt_bt)} Unit{'s' if flt_bt > 1 else ''}"
        except:
            pass

        fcm_given = str(row.get('Inj FCM given (Yes/No)', '')).strip().title()
        fcm_val = 'Yes' if fcm_given == 'Yes' else 'No'
        fcm_fac = str(row.get('Facility Name where FCM given', '')).strip().title()
        if fcm_fac in ('Nan', 'None', '', 'No Facility Found'):
            fcm_fac = ''
        bt_dt_val = format_valid_dd_mmyyyy(row.get(bt_date_col)) if bt_date_col else None
        fcm_dt_val = format_valid_dd_mmyyyy(row.get(fcm_date_col)) if fcm_date_col else None

        # Column AR: PIH Management Done
        pih_mgmt_raw = str(row.get('PIH Management Done (If Yes in PIH) (Methyledopa/Labetalol/Inj. MgSO4/ Nifedipine)', '')).strip()
        if pih_mgmt_raw in ('nan', 'None', '', 'NaT', '-'):
            pih_mgmt_raw = ''

        # Check Abortion (Cols 53 & 54 in HRP Line List)
        raw_ab = str(row.get('Abortion (Induced/Spontaneous/No)', '')).strip()
        raw_ab_p = str(row.get('Place of Abortion (Govt/Pvt)', '')).strip()
        is_hrp_abortion = raw_ab.lower() in ('spontaneous', 'induced')

        # Delivery Information: Delivery Line List takes primary precedence ONLY if matched for this pregnancy
        dt_code = None
        if is_hrp_abortion:
            is_del_final = 2 # 2 = Abortion
            deliv_place_display = f"Abortion ({raw_ab}{f' - {raw_ab_p}' if raw_ab_p else ''})"
            del_cat = 'Abortion'
            final_del_date = '-'
        elif del_info:
            is_del_final = 1
            d_at = del_info.get('del_at', '')
            f_type = del_info.get('fac_type', '')
            f_name = del_info.get('fac_name', '')
            final_del_date = del_info.get('del_date', '-')
            dt_code = normalize_delivery_type_code(del_info.get('del_type')) or (
                normalize_delivery_type_code(row.get(hrp_del_type_col)) if hrp_del_type_col else None
            )

            if f_name and f_name.lower() not in ('nan', 'none', '-'):
                deliv_place_display = f_name.title()
            elif f_type and f_type.lower() not in ('nan', 'none', '-'):
                deliv_place_display = f_type.title()
            elif d_at and d_at.lower() not in ('nan', 'none', '-'):
                deliv_place_display = d_at.title()
            else:
                deliv_place_display = 'Facility'
            del_cat = categorize_delivery_facility(f_name, f_type, d_at)
        else:
            # Fallback to HRP line list columns BE, BG, BH, BM (checking date validity)
            be_place = str(row.get('Place of Delivery', '')).strip()
            bg_type = str(row.get('Facility Type(Govt/Pvt)', '')).strip()
            bh_fac = str(row.get('Facility Name', '')).strip()

            dt_raw_del = parse_date_to_datetime(del_date)
            dt_raw_lmp = parse_date_to_datetime(lmp_date)
            valid_raw_del = False
            if dt_raw_del and dt_raw_lmp:
                gap = (dt_raw_del - dt_raw_lmp).days
                if 0 <= gap <= 330:
                    valid_raw_del = True
            elif dt_raw_del and not dt_raw_lmp:
                valid_raw_del = True

            has_delivery = valid_raw_del or (be_place.lower() not in ('', 'nan', 'none', 'not delivered', '-'))

            if has_delivery:
                is_del_final = 1
                final_del_date = del_date if valid_raw_del else '-'
                dt_code = normalize_delivery_type_code(row.get(hrp_del_type_col)) if hrp_del_type_col else None
                if bh_fac and bh_fac.lower() not in ('nan', 'none', '-'):
                    deliv_place_display = bh_fac.title()
                elif bg_type and bg_type.lower() not in ('nan', 'none', '-'):
                    deliv_place_display = bg_type.title()
                elif be_place and be_place.lower() not in ('nan', 'none', '-'):
                    deliv_place_display = be_place.title()
                else:
                    deliv_place_display = 'Facility'
                del_cat = categorize_delivery_facility(bh_fac, bg_type, be_place)
            else:
                is_del_final = 0
                final_del_date = '-'
                deliv_place_display = 'Pregnant'
                del_cat = 'Not Delivered'

        anm_n_pt, anm_p_pt, cho_n_pt, cho_p_pt = get_hr_contacts(resolved_block, subcenter_name, village_name, anm_map, cho_map, village_to_loc_map)

        p_dict = {
            'y': row['Year'],
            'b': resolved_block,
            'phc': phc_name if phc_name not in ('Nan', 'None', '') else 'Unknown',
            'sub': subcenter_name if subcenter_name not in ('Nan', 'None', '') else 'Unknown',
            'v': village_name if village_name not in ('Nan', 'None', '') else 'Unknown',
            'm': row['reg_month'] if str(row['reg_month']) != 'NaT' else 'Unknown',
            'reg': reg_date_str,
            'd': deliv_place_display,
            'del_cat': del_cat,
            'del_date': final_del_date,
            'sa': 1 if row['is_severe_anemia'] else 0,
            'ma': 1 if row['is_moderate_anemia'] else 0,
            'pi': 1 if row['is_pih'] else 0,
            'gd': is_gdm_final,
            'ls': 1 if row['is_lscs'] else 0,
            'sc': 1 if row['is_sickle'] else 0,
            'tp': 1 if row['is_teenage'] else 0,
            'bh': 1 if row['is_boh'] else 0,
            'tw': 1 if row['is_twin'] else 0,
            'uhrp': 1 if (row['is_uhrp_severe'] or is_gdm_final == 1) else 0,
            'del': is_del_final,
            'is_abortion': 1 if is_hrp_abortion else 0,
            'id': mpid_key,
            'n': str(row.get('Name of Pregnant Woman', 'N/A')).strip().title(),
            'h': husband_name.title() if husband_name else 'N/A',
            'p': mobile_num if mobile_num else 'N/A',
            'a': age_val,
            'lmp': lmp_date,
            'edd': edd_date,
            'f': ', '.join(factors) if factors else 'High Risk',
            'mat': mat_info,
            'hb_v': trim_trailing_none(hb_v),
            'bp_v': trim_trailing_none(bp_v),
            'v_dates': trim_trailing_none(v_dates),
            'alb_v': trim_trailing_none(alb_v),
            'mo_v': trim_trailing_none([clean_mo_str(x) for x in mo_v]),
            'mo_done': mo_done,
            'pe': is_preeclampsia,
            'anm_n': anm_n_pt,
            'anm_p': anm_p_pt,
            'cho_n': cho_n_pt,
            'cho_p': cho_p_pt
        }
        if mat_info != 'No':
            if mat_death_place: p_dict['mat_place'] = mat_death_place
            if mat_death_dir: p_dict['mat_dir'] = mat_death_dir
            if mat_death_indir: p_dict['mat_indir'] = mat_death_indir
        if lr_hb_val is not None: p_dict['lr_hb'] = lr_hb_val
        if bp_adm_val: p_dict['bp_adm'] = bp_adm_val
        if is_doses: p_dict['is_doses'] = is_doses
        if bt_val != 'No': p_dict['bt'] = bt_val
        if bt_dt_val: p_dict['bt_dt'] = bt_dt_val
        if fcm_val == 'Yes':
            p_dict['fcm'] = 'Yes'
            if fcm_fac: p_dict['fcm_fac'] = fcm_fac
        if fcm_dt_val: p_dict['fcm_dt'] = fcm_dt_val
        if pih_mgmt_raw: p_dict['pih_mgmt'] = pih_mgmt_raw
        if str(row.get('On MNT', '')).strip().lower() == 'yes': p_dict['gdm_mnt'] = 'Yes'
        if str(row.get('On Metformin', '')).strip().lower() == 'yes': p_dict['gdm_met'] = 'Yes'
        if str(row.get('On Insulin', '')).strip().lower() == 'yes': p_dict['gdm_ins'] = 'Yes'
        if str(row.get('GDM Mangement', '')).strip().lower() == 'yes': p_dict['gdm_mgmt_at'] = 'Yes'
        for og_k in ('og1', 'og2', 'og1_dt', 'og1_fac', 'og2_dt', 'og2_fac'):
            if og_info.get(og_k) is not None:
                p_dict[og_k] = og_info[og_k]
        if is_del_final == 1 and dt_code in ('V', 'C', 'A'):
            p_dict['dt'] = dt_code

        patients_list.append(p_dict)

    # Enrich ANC records with Delivery line list and HRP risk tags
    hrp_patient_map = {p['id']: p for p in patients_list}
    for r in anc_records:
        mpid = r['id']
        del_info = find_matching_delivery(delivery_lookup.get(mpid, []), r.get('lmp'), r.get('reg'), r.get('y'))
        
        # Check delivery line list for valid current delivery
        if del_info and not r.get('is_abortion'):
            r['del'] = 1
            f_name = del_info.get('fac_name', '')
            f_type = del_info.get('fac_type', '')
            d_at = del_info.get('del_at', '')
            if f_name and f_name.lower() not in ('nan', 'none', '-'):
                r['d'] = f_name.title()
            elif f_type and f_type.lower() not in ('nan', 'none', '-'):
                r['d'] = f_type.title()
            elif d_at and d_at.lower() not in ('nan', 'none', '-'):
                r['d'] = d_at.title()
            else:
                r['d'] = 'Facility'
            r['del_cat'] = categorize_delivery_facility(f_name, f_type, d_at)
            if del_info.get('del_date') and del_info.get('del_date') != '-':
                r['del_date'] = del_info['del_date']
            if del_info.get('hb_lr') is not None:
                r['lr_hb'] = del_info['hb_lr']
            if del_info.get('bp_adm'):
                r['bp_adm'] = del_info['bp_adm']
            if del_info.get('mat_death'):
                if not r.get('mat') or r.get('mat') == 'No':
                    r['mat'] = 'Yes'
            dt_code = normalize_delivery_type_code(del_info.get('del_type'))
            if dt_code in ('V', 'C', 'A'):
                r['dt'] = dt_code

        if mpid in hrp_patient_map:
            hp = hrp_patient_map[mpid]
            r['hrp'] = 1
            r['sa'] = hp.get('sa', 0)
            r['ma'] = hp.get('ma', 0)
            r['pi'] = hp.get('pi', 0)
            if hp.get('gd', 0) == 1 or r.get('gd', 0) == 1:
                r['gd'] = 1
                r['uhrp'] = 1
                hp['gd'] = 1
                hp['uhrp'] = 1
                if 'GDM' not in hp.get('f', ''):
                    hp['f'] = (hp['f'] + ', GDM') if hp.get('f') and hp['f'] not in ('N/A', 'High Risk Pregnancy') else 'GDM'
            else:
                r['gd'] = 0
            for og_k in ('og1', 'og2', 'og1_dt', 'og1_fac', 'og2_dt', 'og2_fac'):
                if hp.get(og_k) is not None and r.get(og_k) is None: r[og_k] = hp[og_k]
                if r.get(og_k) is not None and hp.get(og_k) is None: hp[og_k] = r[og_k]
            r['ls'] = hp.get('ls', 0)
            r['sc'] = hp.get('sc', 0)
            r['tp'] = hp.get('tp', 0)
            r['bh'] = hp.get('bh', 0)
            r['tw'] = hp.get('tw', 0)
            r['uhrp'] = hp.get('uhrp', 0)
            r['pe'] = hp.get('pe', 0)
            if hp.get('f') and hp.get('f') != 'N/A':
                r['f'] = hp.get('f')
            if hp.get('is_doses'):
                r['is_doses'] = hp.get('is_doses')
            if hp.get('bt') and hp.get('bt') != 'No':
                r['bt'] = hp.get('bt')
            if hp.get('bt_dt'):
                r['bt_dt'] = hp['bt_dt']
            if hp.get('fcm') == 'Yes':
                r['fcm'] = 'Yes'
                if hp.get('fcm_fac'): r['fcm_fac'] = hp.get('fcm_fac')
            if hp.get('fcm_dt'):
                r['fcm_dt'] = hp['fcm_dt']
            if hp.get('mat') and hp.get('mat') != 'No':
                r['mat'] = hp['mat']
                if hp.get('mat_place'): r['mat_place'] = hp.get('mat_place')
                if hp.get('mat_dir'): r['mat_dir'] = hp.get('mat_dir')
                if hp.get('mat_indir'): r['mat_indir'] = hp.get('mat_indir')
            if hp.get('lr_hb') is not None and r.get('lr_hb') is None:
                r['lr_hb'] = hp.get('lr_hb')
            if hp.get('bp_adm') and not r.get('bp_adm'):
                r['bp_adm'] = hp.get('bp_adm')
            if hp.get('pih_mgmt'): r['pih_mgmt'] = hp.get('pih_mgmt')
            if hp.get('gdm_mnt') == 'Yes': r['gdm_mnt'] = 'Yes'
            if hp.get('gdm_met') == 'Yes': r['gdm_met'] = 'Yes'
            if hp.get('gdm_ins') == 'Yes': r['gdm_ins'] = 'Yes'
            if hp.get('del') == 2 or hp.get('is_abortion') == 1:
                r['del'] = 2
                r['is_abortion'] = 1
                r['d'] = hp.get('d', 'Abortion')
                r['del_cat'] = 'Abortion'
                r.pop('dt', None)
            elif hp.get('del') == 1 and not r.get('is_abortion'):
                r['del'] = 1
                r['d'] = hp.get('d', 'Facility')
                r['del_cat'] = hp.get('del_cat', 'Facility')
                if hp.get('del_date') and hp.get('del_date') != '-':
                    r['del_date'] = hp['del_date']
                if not r.get('dt') and hp.get('dt') in ('V', 'C', 'A'):
                    r['dt'] = hp['dt']
            elif hp.get('del') == 0 and not r.get('is_abortion') and r.get('del') != 1:
                r['del'] = 0
                r['d'] = 'Pregnant'
                r['del_cat'] = 'Not Delivered'
                r['del_date'] = '-'
                r.pop('dt', None)
            if hp.get('phc') and hp.get('phc') != 'Unknown':
                r['phc'] = hp['phc']
            if hp.get('anm_n') and not r.get('anm_n'): r['anm_n'] = hp['anm_n']
            if hp.get('anm_p') and not r.get('anm_p'): r['anm_p'] = hp['anm_p']
            if hp.get('cho_n') and not r.get('cho_n'): r['cho_n'] = hp['cho_n']
            if hp.get('cho_p') and not r.get('cho_p'): r['cho_p'] = hp['cho_p']
            if r.get('anm_n') and not hp.get('anm_n'): hp['anm_n'] = r['anm_n']
            if r.get('anm_p') and not hp.get('anm_p'): hp['anm_p'] = r['anm_p']
            if r.get('cho_n') and not hp.get('cho_n'): hp['cho_n'] = r['cho_n']
            if r.get('cho_p') and not hp.get('cho_p'): hp['cho_p'] = r['cho_p']

    # Ensure all maternal deaths from delivery linelist are included
    anc_mpids_set = {r['id'] for r in anc_records}
    patients_mpids_set = {p['id'] for p in patients_list}
    for mpid, d_entries in delivery_lookup.items():
        if isinstance(d_entries, dict):
            d_entries = [d_entries]
        for d_info in d_entries:
            if d_info.get('mat_death'):
                b_str = d_info.get('b') or 'Unknown'
                sub_str = d_info.get('sub') or 'Unknown'
                v_str = d_info.get('v') or 'Unknown'
                b_lower = b_str.lower()
                sub_lower = sub_str.lower()
                mapped_phc = sub_to_phc_map.get((b_lower, sub_lower)) or sub_to_phc_map.get(sub_lower)
                if not mapped_phc:
                    c_sub = sub_lower.replace('shc ', '').replace('sc ', '').replace('shc', '').strip()
                    mapped_phc = sub_to_phc_map.get((b_lower, c_sub)) or sub_to_phc_map.get(c_sub)
                if not mapped_phc and v_str not in ('Unknown', 'N/A', '', 'Nan', 'None'):
                    cv = clean_v_key(v_str)
                    v_res = village_to_loc_map.get((b_lower, cv)) or village_to_loc_map.get(cv)
                    if v_res and v_res[0]:
                        mapped_phc = v_res[0]
                        if sub_str in ('Unknown', 'N/A', '') and v_res[1]:
                            sub_str = v_res[1]
                phc_str = mapped_phc if mapped_phc else 'Unknown'

                anm_n_d, anm_p_d, cho_n_d, cho_p_d = get_hr_contacts(b_str, sub_str, v_str, anm_map, cho_map, village_to_loc_map)
                md_dt = normalize_delivery_type_code(d_info.get('del_type'))

                if mpid not in anc_mpids_set:
                    mat_anc_dict = {
                        'id': mpid,
                        'n': d_info.get('n', 'N/A'),
                        'h': d_info.get('h', 'N/A'),
                        'b': b_str,
                        'sub': sub_str,
                        'v': d_info.get('v', 'Unknown'),
                        'lmp': d_info.get('lmp', '-'),
                        'edd': d_info.get('edd', '-'),
                        'a': d_info.get('a', '-'),
                        'p': d_info.get('p', 'N/A'),
                        'del': 1,
                        'is_abortion': 0,
                        'd': d_info.get('fac_name') or d_info.get('fac_type') or 'Facility',
                        'del_cat': categorize_delivery_facility(d_info.get('fac_name'), d_info.get('fac_type'), d_info.get('del_at')),
                        'del_date': d_info.get('del_date', '-'),
                        'hrp': 0,
                        'phc': phc_str,
                        'y': get_fiscal_year(d_info.get('del_date')),
                        'mat': f"Yes ({d_info.get('del_date')})" if d_info.get('del_date') and d_info.get('del_date') != '-' else 'Yes',
                        'mat_place': d_info.get('fac_name', ''),
                        'mat_dir': '',
                        'mat_indir': '',
                        'v_dates': [],
                        'hb_v': [],
                        'bp_v': [],
                        'alb_v': [],
                        'mo_v': [],
                        'mo_done': 0,
                        'lr_hb': d_info.get('hb_lr'),
                        'bp_adm': d_info.get('bp_adm', ''),
                        'anm_n': anm_n_d,
                        'anm_p': anm_p_d,
                        'cho_n': cho_n_d,
                        'cho_p': cho_p_d
                    }
                    if md_dt in ('V', 'C', 'A'):
                        mat_anc_dict['dt'] = md_dt
                    anc_records.append(mat_anc_dict)
                    anc_mpids_set.add(mpid)

                if mpid not in patients_mpids_set:
                    mat_p_dict = {
                        'y': get_fiscal_year(d_info.get('del_date')),
                        'b': b_str,
                        'phc': phc_str,
                        'sub': sub_str,
                        'v': d_info.get('v', 'Unknown'),
                        'm': 'Unknown',
                        'reg': '-',
                        'd': d_info.get('fac_name') or d_info.get('fac_type') or 'Facility',
                        'del_cat': categorize_delivery_facility(d_info.get('fac_name'), d_info.get('fac_type'), d_info.get('del_at')),
                        'del_date': d_info.get('del_date', '-'),
                        'sa': 0, 'ma': 0, 'pi': 0, 'gd': 0, 'ls': 0, 'sc': 0, 'tp': 0, 'bh': 0, 'tw': 0,
                        'uhrp': 1,
                        'del': 1,
                        'is_abortion': 0,
                        'id': mpid,
                        'n': d_info.get('n', 'N/A'),
                        'h': d_info.get('h', 'N/A'),
                        'p': d_info.get('p', 'N/A'),
                        'a': d_info.get('a', '-'),
                        'lmp': d_info.get('lmp', '-'),
                        'edd': d_info.get('edd', '-'),
                        'f': 'Maternal Death',
                        'mat': f"Yes ({d_info.get('del_date')})" if d_info.get('del_date') and d_info.get('del_date') != '-' else 'Yes',
                        'mat_place': d_info.get('fac_name', ''),
                        'mat_dir': '',
                        'mat_indir': '',
                        'nnd': 'No',
                        'hb_v': [], 'bp_v': [], 'v_dates': [], 'alb_v': [], 'mo_v': [],
                        'mo_done': 0,
                        'pe': 0,
                        'lr_hb': d_info.get('hb_lr'),
                        'bp_adm': d_info.get('bp_adm', ''),
                        'is_doses': [], 'bt': 'No', 'fcm': 'No', 'fcm_fac': '', 'pih_mgmt': '',
                        'gdm_mnt': 'No', 'gdm_met': 'No', 'gdm_ins': 'No', 'gdm_mgmt_at': 'No',
                        'anm_n': anm_n_d,
                        'anm_p': anm_p_d,
                        'cho_n': cho_n_d,
                        'cho_p': cho_p_d
                    }
                    if md_dt in ('V', 'C', 'A'):
                        mat_p_dict['dt'] = md_dt
                    patients_list.append(mat_p_dict)
                    patients_mpids_set.add(mpid)

    # Ensure any GDM positive mother identified in ANC screening is tracked in patients_list
    for r in anc_records:
        if r.get('gd') == 1 and r['id'] not in patients_mpids_set:
            gdm_dict = {
                'y': r.get('y', '2026-27'),
                'b': r.get('b', 'Unknown'),
                'phc': r.get('phc', 'Unknown'),
                'sub': r.get('sub', 'Unknown'),
                'v': r.get('v', 'Unknown'),
                'm': 'Unknown',
                'reg': r.get('reg', '-'),
                'd': r.get('d', 'Pregnant'),
                'del_cat': r.get('del_cat', 'Not Delivered'),
                'del_date': r.get('del_date', '-'),
                'sa': 0, 'ma': 0, 'pi': 0, 'gd': 1, 'ls': 0, 'sc': 0, 'tp': 0, 'bh': 0, 'tw': 0,
                'uhrp': 1,
                'del': r.get('del', 0),
                'is_abortion': r.get('is_abortion', 0),
                'id': r['id'],
                'n': r.get('n', 'N/A'),
                'h': r.get('h', 'N/A'),
                'p': r.get('p', 'N/A'),
                'a': r.get('a', '-'),
                'lmp': r.get('lmp', '-'),
                'edd': r.get('edd', '-'),
                'f': 'GDM',
                'mat': r.get('mat', 'No'),
                'hb_v': r.get('hb_v', []),
                'bp_v': r.get('bp_v', []),
                'v_dates': r.get('v_dates', []),
                'alb_v': r.get('alb_v', []),
                'mo_v': r.get('mo_v', []),
                'mo_done': r.get('mo_done', 0),
                'pe': 0,
                'lr_hb': r.get('lr_hb'),
                'bp_adm': r.get('bp_adm', ''),
                'anm_n': r.get('anm_n', 'N/A'),
                'anm_p': r.get('anm_p', ''),
                'cho_n': r.get('cho_n', 'N/A'),
                'cho_p': r.get('cho_p', '')
            }
            for og_k in ('og1', 'og2', 'og1_dt', 'og1_fac', 'og2_dt', 'og2_fac'):
                if r.get(og_k) is not None: gdm_dict[og_k] = r[og_k]
            if r.get('del') == 1 and r.get('dt') in ('V', 'C', 'A'):
                gdm_dict['dt'] = r['dt']
            patients_list.append(gdm_dict)
            patients_mpids_set.add(r['id'])

    nmr_list = []
    nmr_by_factor = {'Severe Anemia': 0, 'PIH': 0, 'GDM': 0, 'Previous LSCS': 0, 'Sickle Cell': 0, 'Teenage': 0}

    data_object = {
        'gen_date': datetime.datetime.now().strftime('%d-%m-%Y'),
        'district_name': district_name,
        'blocks': blocks_list,
        'hrp_raw_counts': hrp_raw_counts,
        'anc_counts': anc_counts,
        'monthly_delivery_stats': monthly_delivery_stats,
        'delivery_type_stats': delivery_type_stats,
        'nmr_by_factor': nmr_by_factor,
        'nmr_total_matched': 0,
        'nmr_total_nnd': 0,
        'patients': patients_list,
        'anc_patients': anc_records,
        'nmr_matches': nmr_list,
        'shc_master': shc_master,
    }

    output_path = os.path.join(WORKSPACE, "data.js")
    with open(output_path, "w", encoding='utf-8') as f:
        f.write("/* Auto-generated by update_dashboard.py */\n")
        f.write("const DASHBOARD_DATA = ")
        json.dump(data_object, f, ensure_ascii=False, separators=(',', ':'))
        f.write(";\n")

    # Automatically generate updated SOP PDF and Standalone HTML
    try:
        import generate_sop_pdf
        sop_path = os.path.join(WORKSPACE, "UHRP_Dashboard_SOP.pdf")
        generate_sop_pdf.build_sop_pdf(sop_path, district_name=district_name, blocks=blocks_list)
    except Exception as e:
        print(f"  WARNING: Could not generate SOP PDF: {e}")

    elapsed = time.time() - start_time
    print(f"\n{'='*60}")
    print(f"  SUCCESS — Dashboard data (data.js) & SOP PDF updated!")
    print(f"  Data Output:    {output_path}")
    print(f"  Dashboard Page: {os.path.join(WORKSPACE, 'index.html')}")
    print(f"  SOP Output:     {os.path.join(WORKSPACE, 'UHRP_Dashboard_SOP.pdf')}")
    print(f"  UHRP cohort:    {len(patients_list)}")
    print(f"  ANC denominators: {anc_counts}")
    print(f"  Time: {elapsed:.1f}s")
    print(f"{'='*60}")

    # Automatically push updated files to GitHub
    if push_updates:
        git_push_updates()

def git_push_updates():
    """Automatically stages, commits, and pushes updated dashboard files to GitHub."""
    import subprocess
    print(f"\n{'='*60}")
    print("  AUTOMATIC GITHUB REPOSITORY SYNC")
    print(f"{'='*60}")
    try:
        git_check = subprocess.run(
            ["git", "rev-parse", "--is-inside-work-tree"],
            cwd=WORKSPACE,
            capture_output=True,
            text=True,
            check=False
        )
        if git_check.returncode != 0:
            print("  INFO: Not a git repository or git command not found. Skipping auto-push.")
            return

        # Stage updated project files
        print("  Staging updated dashboard project files (git add .)...")
        subprocess.run(["git", "add", "."], cwd=WORKSPACE, check=True, capture_output=True, text=True)

        status_proc = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=WORKSPACE,
            capture_output=True,
            text=True,
            check=True
        )

        has_changes = bool(status_proc.stdout.strip())
        now_str = datetime.datetime.now().strftime("%d-%m-%Y %H:%M")

        if has_changes:
            commit_msg = f"Auto-update UHRP dashboard data: {now_str}"
            print(f"  Committing changes: '{commit_msg}'...")
            subprocess.run(
                ["git", "commit", "-m", commit_msg],
                cwd=WORKSPACE,
                capture_output=True,
                text=True,
                check=True
            )
            print("  Commit successful.")
        else:
            print("  No new local file changes to commit. Checking remote sync status...")

        print("  Pushing to GitHub (origin)...")
        push_proc = subprocess.run(
            ["git", "push", "origin", "HEAD"],
            cwd=WORKSPACE,
            capture_output=True,
            text=True,
            check=True,
            timeout=120
        )
        print("  SUCCESS: Project files successfully pushed to GitHub!")

    except subprocess.TimeoutExpired:
        print("  WARNING: Git push timed out after 120s. Please check network connectivity.")
    except subprocess.CalledProcessError as e:
        err_msg = e.stderr.strip() if e.stderr else str(e)
        print(f"  WARNING: Git auto-push encountered an issue: {err_msg}")
        print("  You can push manually anytime using: git push")
    except Exception as e:
        print(f"  WARNING: Git auto-push error: {e}")

if __name__ == "__main__":
    no_push = "--no-push" in sys.argv[1:]
    main(push_updates=not no_push)
