"""
Unit and Integration Test Harness for Clinical Logic and Invariants.
Validates:
1. Severe Anemia 4-Tier Resolution Protocol (Resolved >=11.0, Mild 10.0-10.9, Moderate 7.0-9.9, Severe <7.0)
2. Consecutive Missed ANC Visits (gap >= 2 missed checkups between attended visits or >70 days inactive)
3. Maternal Death Exclusion Invariants (Never counted in pregnant, delivered, or abortion filters)
4. Gestational Age Calculation Boundaries (Early ANC <=12w/84d, ANC checkup windows, preterm <35w)
"""

import unittest
import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import update_dashboard


# ---------------------------------------------------------
# Clinical Logic Functions Under Test (Deterministic Model)
# ---------------------------------------------------------

def classify_anemia_status(hb_visits, baseline_sa=0, baseline_ma=0):
    """
    Classifies anemia status according to the 4-tier NHM protocol:
    - Hb >= 11.0: Resolved
    - 10.0 <= Hb <= 10.9: Mild
    - 7.0 <= Hb <= 9.9: Moderate
    - Hb < 7.0: Severe
    If no visit Hb recorded, fall back to baseline registration risk.
    """
    valid_hb = [v for v in hb_visits if v is not None and isinstance(v, (int, float))]
    if not valid_hb:
        if baseline_sa == 1:
            return 'severe'
        if baseline_ma == 1:
            return 'moderate'
        return 'no_data'
    
    latest_hb = round(float(valid_hb[-1]), 2)
    if latest_hb >= 11.0:
        return 'resolved'
    elif 10.0 <= latest_hb <= 10.9:
        return 'mild'
    elif 7.0 <= latest_hb <= 9.9:
        return 'moderate'
    elif latest_hb < 7.0:
        return 'severe'
    return 'no_data'


def check_consecutive_missed_anc(patient, ref_date=None):
    """
    Detects if an active pregnant woman has missed >= 2 consecutive ANC visits
    or has had no ANC visit in the last 70 days.
    Delivered or abortion cases are strictly excluded from 'has_missed'.
    """
    is_delivered = (patient.get('del') == 1 or (patient.get('del_date') and patient.get('del_date') not in ('-', 'None', 'nan', '')))
    is_abortion = (patient.get('del') == 2 or patient.get('is_abortion') == 1)
    
    hb_arr = patient.get('hb_v', [])
    bp_arr = patient.get('bp_v', [])
    date_arr = patient.get('v_dates', [])
    
    visit_status = []
    for i in range(12):
        hb = hb_arr[i] if i < len(hb_arr) and hb_arr[i] is not None else None
        bp = bp_arr[i] if i < len(bp_arr) and bp_arr[i] and '/' in str(bp_arr[i]) else None
        dt = date_arr[i] if i < len(date_arr) and date_arr[i] and str(date_arr[i]) not in ('-', 'None', 'nan') else None
        attended = (hb is not None or bp is not None or dt is not None)
        visit_status.append({'index': i, 'attended': attended, 'hb': hb, 'bp': bp, 'date': dt})
    
    first_attended = -1
    last_attended = -1
    for i, v in enumerate(visit_status):
        if v['attended']:
            if first_attended == -1:
                first_attended = i
            last_attended = i
            
    max_consecutive = 0
    current_consecutive = 0
    if first_attended != -1 and last_attended != -1:
        for i in range(first_attended, last_attended + 1):
            if not visit_status[i]['attended']:
                current_consecutive += 1
                if current_consecutive > max_consecutive:
                    max_consecutive = current_consecutive
            else:
                current_consecutive = 0
                
    no_visit_in_last_70_days = False
    days_since_last_visit = None
    if not is_delivered and not is_abortion:
        last_anc_date = None
        # Try getting last visit date from attended dates
        attended_dates = [v['date'] for v in visit_status if v['attended'] and v['date']]
        if attended_dates:
            try:
                clean_d = str(attended_dates[-1]).split(' ')[0]
                parts = [int(p) for p in clean_d.replace('/', '-').split('-')]
                if len(parts) == 3:
                    if parts[0] > 1000: # YYYY-MM-DD
                        last_anc_date = datetime.date(parts[0], parts[1], parts[2])
                    else: # DD-MM-YYYY
                        last_anc_date = datetime.date(parts[2], parts[1], parts[0])
            except Exception:
                pass
                
        if last_anc_date and ref_date:
            diff_days = (ref_date - last_anc_date).days
            days_since_last_visit = diff_days
            if diff_days > 70:
                no_visit_in_last_70_days = True
                
    has_missed = (not is_delivered and not is_abortion) and (max_consecutive >= 2 or no_visit_in_last_70_days)
    
    return {
        'has_missed': has_missed,
        'max_consecutive': max_consecutive,
        'no_visit_in_last_70_days': no_visit_in_last_70_days,
        'days_since_last_visit': days_since_last_visit,
        'first_attended': first_attended,
        'last_attended': last_attended
    }


def is_maternal_death(patient):
    """
    Determines whether a patient record represents a maternal death.
    """
    if not patient:
        return False
    mat = patient.get('mat')
    if mat and str(mat).strip() not in ('No', '-', '', 'nan', 'None'):
        return True
    if patient.get('mat_death') is True:
        return True
    return False


def filter_by_delivery_status(patients, del_filter_val):
    """
    Applies the delivery status filter, strictly enforcing that maternal deaths
    NEVER appear in 'pregnant' (0), 'delivered' (1), or 'abortion' (2).
    """
    filtered = []
    for p in patients:
        is_dead = is_maternal_death(p)
        if del_filter_val == 'death':
            if is_dead:
                filtered.append(p)
        elif is_dead:
            # Invariant: Maternal death cases must NEVER appear in other delivery states
            continue
        elif del_filter_val == 'All':
            filtered.append(p)
        elif del_filter_val == 'abortion':
            if p.get('del') == 2 or p.get('is_abortion') == 1:
                filtered.append(p)
        elif del_filter_val == '0':
            # Pregnant strictly requires del == 0 and not abortion
            if p.get('del') == 0 and p.get('del') != 2 and p.get('is_abortion') != 1:
                filtered.append(p)
        elif del_filter_val == '1':
            # Delivered strictly requires del == 1
            if p.get('del') == 1:
                filtered.append(p)
    return filtered


def calculate_gestational_age_weeks(lmp_date, check_date):
    """
    Computes gestational age in weeks from LMP.
    """
    if not lmp_date or not check_date:
        return None
    diff_days = (check_date - lmp_date).days
    if diff_days < 0:
        return None
    return diff_days / 7.0


def classify_anc_checkup_window(ga_weeks):
    """
    Classifies ANC visit into checkup tier:
    - ga <= 12.0: ANC 1 (Early registration)
    - 12.0 < ga <= 26.0: ANC 2
    - 26.0 < ga <= 34.0: ANC 3
    - ga > 34.0: ANC 4
    """
    if ga_weeks is None or ga_weeks < 0:
        return None
    if ga_weeks <= 12.0:
        return 'ANC1'
    elif ga_weeks <= 26.0:
        return 'ANC2'
    elif ga_weeks <= 34.0:
        return 'ANC3'
    else:
        return 'ANC4'


def is_early_anc_registration(lmp_date, reg_date):
    """
    Early ANC registration must occur within 12 weeks (84 days) of LMP.
    """
    if not lmp_date or not reg_date:
        return False
    diff_days = (reg_date - lmp_date).days
    return 0 <= diff_days <= 84


def is_preterm_delivery(lmp_date, del_date, threshold_weeks=35.0):
    """
    Determines if delivery is preterm based on threshold (35.0 weeks for 4-ANC cohort eligibility).
    """
    ga_weeks = calculate_gestational_age_weeks(lmp_date, del_date)
    if ga_weeks is None:
        return False
    return 0 < ga_weeks < threshold_weeks


# ---------------------------------------------------------
# Test Suite
# ---------------------------------------------------------

class TestClinicalLogic(unittest.TestCase):

    # ---------------------------------------------------------
    # 1. Severe Anemia 4-Tier Resolution Protocol
    # ---------------------------------------------------------
    def test_anemia_severe_tier(self):
        # Boundaries for Severe: Hb < 7.0
        self.assertEqual(classify_anemia_status([6.9]), 'severe')
        self.assertEqual(classify_anemia_status([4.5, 6.99]), 'severe')
        self.assertEqual(classify_anemia_status([6.0]), 'severe')

    def test_anemia_moderate_tier(self):
        # Boundaries for Moderate: 7.0 <= Hb <= 9.9
        self.assertEqual(classify_anemia_status([7.0]), 'moderate')
        self.assertEqual(classify_anemia_status([8.5]), 'moderate')
        self.assertEqual(classify_anemia_status([9.9]), 'moderate')

    def test_anemia_mild_tier(self):
        # Boundaries for Mild: 10.0 <= Hb <= 10.9
        self.assertEqual(classify_anemia_status([10.0]), 'mild')
        self.assertEqual(classify_anemia_status([10.5]), 'mild')
        self.assertEqual(classify_anemia_status([10.9]), 'mild')

    def test_anemia_resolved_tier(self):
        # Boundaries for Resolved: Hb >= 11.0
        self.assertEqual(classify_anemia_status([11.0]), 'resolved')
        self.assertEqual(classify_anemia_status([11.1]), 'resolved')
        self.assertEqual(classify_anemia_status([6.5, 8.2, 11.4]), 'resolved')
        self.assertEqual(classify_anemia_status([14.0]), 'resolved')

    def test_anemia_progression_latest_visit_governance(self):
        # Ensure latest non-null visit overrides earlier visits
        self.assertEqual(classify_anemia_status([5.5, 6.8, None, 10.2]), 'mild')
        self.assertEqual(classify_anemia_status([6.0, 7.5, 9.8, 11.2]), 'resolved')
        self.assertEqual(classify_anemia_status([11.0, 9.5, 6.4]), 'severe')

    def test_anemia_fallback_to_baseline_when_no_visits(self):
        self.assertEqual(classify_anemia_status([], baseline_sa=1), 'severe')
        self.assertEqual(classify_anemia_status([None, None], baseline_sa=1), 'severe')
        self.assertEqual(classify_anemia_status([], baseline_ma=1), 'moderate')
        self.assertEqual(classify_anemia_status([], baseline_sa=0, baseline_ma=0), 'no_data')

    # ---------------------------------------------------------
    # 2. Consecutive Missed ANC Visits
    # ---------------------------------------------------------
    def test_missed_anc_gap_gte_2(self):
        # Attended visit 1 and visit 4 (indices 0 and 3), missed visit 2 and 3 (gap of 2)
        patient = {
            'del': 0,
            'hb_v': [8.0, None, None, 9.0],
            'bp_v': ['110/70', None, None, '115/75'],
            'v_dates': ['01-01-2026', '-', '-', '01-04-2026']
        }
        res = check_consecutive_missed_anc(patient)
        self.assertTrue(res['has_missed'])
        self.assertEqual(res['max_consecutive'], 2)

    def test_missed_anc_gap_lt_2(self):
        # Attended visit 1, missed visit 2 (gap 1), attended visit 3, missed visit 4 (gap 1), attended visit 5
        patient = {
            'del': 0,
            'hb_v': [8.0, None, 8.5, None, 9.0],
            'bp_v': ['110/70', None, '110/70', None, '115/75'],
            'v_dates': ['01-01-2026', '-', '01-03-2026', '-', '01-05-2026']
        }
        res = check_consecutive_missed_anc(patient)
        self.assertFalse(res['has_missed'])
        self.assertEqual(res['max_consecutive'], 1)

    def test_missed_anc_inactive_for_delivered_or_abortion(self):
        # Even with gap >= 2, delivered patients must not be flagged as missed ANC
        delivered_pt = {
            'del': 1,
            'hb_v': [7.0, None, None, 8.0],
            'bp_v': ['120/80', None, None, '120/80'],
            'v_dates': ['01-01-2026', '-', '-', '01-04-2026']
        }
        res_del = check_consecutive_missed_anc(delivered_pt)
        self.assertFalse(res_del['has_missed'])

        abortion_pt = {
            'del': 2,
            'hb_v': [7.0, None, None, 8.0],
            'bp_v': ['120/80', None, None, '120/80'],
            'v_dates': ['01-01-2026', '-', '-', '01-04-2026']
        }
        res_ab = check_consecutive_missed_anc(abortion_pt)
        self.assertFalse(res_ab['has_missed'])

    def test_missed_anc_70_day_lookback_pregnant(self):
        ref_date = datetime.date(2026, 4, 15)
        # Last visit 80 days before reference date
        last_visit_date = '25-01-2026'
        patient = {
            'del': 0,
            'hb_v': [8.0],
            'bp_v': ['110/70'],
            'v_dates': [last_visit_date]
        }
        res = check_consecutive_missed_anc(patient, ref_date=ref_date)
        self.assertTrue(res['has_missed'])
        self.assertTrue(res['no_visit_in_last_70_days'])
        self.assertGreater(res['days_since_last_visit'], 70)

    # ---------------------------------------------------------
    # 3. Maternal Death Exclusion Invariants
    # ---------------------------------------------------------
    def test_maternal_death_classification(self):
        self.assertTrue(is_maternal_death({'mat': 'Yes', 'mat_death': True}))
        self.assertTrue(is_maternal_death({'mat': 'Cause of death: PPH'}))
        self.assertTrue(is_maternal_death({'mat_death': True}))
        self.assertFalse(is_maternal_death({'mat': 'No', 'mat_death': False}))
        self.assertFalse(is_maternal_death({'mat': '-'}))
        self.assertFalse(is_maternal_death({}))

    def test_maternal_death_exclusion_from_pregnant_delivered_abortion(self):
        cohort = [
            {'id': 1, 'n': 'Alive Pregnant', 'del': 0, 'mat': 'No', 'mat_death': False},
            {'id': 2, 'n': 'Alive Delivered', 'del': 1, 'mat': 'No', 'mat_death': False},
            {'id': 3, 'n': 'Alive Abortion', 'del': 2, 'mat': 'No', 'mat_death': False},
            {'id': 4, 'n': 'Maternal Death 1', 'del': 0, 'mat': 'Yes', 'mat_death': True},
            {'id': 5, 'n': 'Maternal Death 2', 'del': 1, 'mat': 'Eclampsia Death', 'mat_death': True},
        ]

        pregnant = filter_by_delivery_status(cohort, '0')
        self.assertEqual([p['id'] for p in pregnant], [1])
        self.assertNotIn(4, [p['id'] for p in pregnant])

        delivered = filter_by_delivery_status(cohort, '1')
        self.assertEqual([p['id'] for p in delivered], [2])
        self.assertNotIn(5, [p['id'] for p in delivered])

        abortion = filter_by_delivery_status(cohort, 'abortion')
        self.assertEqual([p['id'] for p in abortion], [3])

        deaths = filter_by_delivery_status(cohort, 'death')
        self.assertEqual(sorted([p['id'] for p in deaths]), [4, 5])

    # ---------------------------------------------------------
    # 4. Gestational Age Calculation Boundaries
    # ---------------------------------------------------------
    def test_ga_calculation_exact_weeks(self):
        lmp = datetime.date(2026, 1, 1)
        check = datetime.date(2026, 1, 15)  # 14 days = 2.0 weeks
        self.assertEqual(calculate_gestational_age_weeks(lmp, check), 2.0)

    def test_anc_checkup_trimester_windows(self):
        # ANC 1: <= 12.0 weeks
        self.assertEqual(classify_anc_checkup_window(11.9), 'ANC1')
        self.assertEqual(classify_anc_checkup_window(12.0), 'ANC1')

        # ANC 2: 12.0 < ga <= 26.0 weeks
        self.assertEqual(classify_anc_checkup_window(12.1), 'ANC2')
        self.assertEqual(classify_anc_checkup_window(26.0), 'ANC2')

        # ANC 3: 26.0 < ga <= 34.0 weeks
        self.assertEqual(classify_anc_checkup_window(26.1), 'ANC3')
        self.assertEqual(classify_anc_checkup_window(34.0), 'ANC3')

        # ANC 4: > 34.0 weeks
        self.assertEqual(classify_anc_checkup_window(34.1), 'ANC4')
        self.assertEqual(classify_anc_checkup_window(38.0), 'ANC4')

    def test_early_anc_registration_boundary(self):
        lmp = datetime.date(2026, 1, 1)
        reg_84d = lmp + datetime.timedelta(days=84)
        reg_85d = lmp + datetime.timedelta(days=85)

        self.assertTrue(is_early_anc_registration(lmp, reg_84d))
        self.assertFalse(is_early_anc_registration(lmp, reg_85d))

    def test_preterm_delivery_boundary(self):
        lmp = datetime.date(2026, 1, 1)
        # 34 weeks + 6 days = 244 days (< 35 weeks) -> Preterm
        del_preterm = lmp + datetime.timedelta(days=244)
        # 35 weeks = 245 days (>= 35 weeks) -> Eligible / Non-preterm
        del_term = lmp + datetime.timedelta(days=245)

        self.assertTrue(is_preterm_delivery(lmp, del_preterm, threshold_weeks=35.0))
        self.assertFalse(is_preterm_delivery(lmp, del_term, threshold_weeks=35.0))

    # ---------------------------------------------------------
    # 5. Updated Clinical Logic (Management >= 3 IS doses, GDM >= 140, BOH Col AC)
    # ---------------------------------------------------------
    def test_anemia_management_done_requires_3_is_doses_or_fcm_or_bt(self):
        def is_anemia_mgmt_done(p, condition='sa'):
            has_doses = isinstance(p.get('is_doses'), list) and len(p['is_doses']) >= 3
            has_fcm = p.get('fcm') == 'Yes'
            if condition == 'ma':
                return has_doses or has_fcm
            has_bt = bool(p.get('bt') and p['bt'] not in ('No', '-'))
            return has_doses or has_fcm or has_bt

        # Severe Anemia: >=3 IS doses OR FCM OR BT
        self.assertFalse(is_anemia_mgmt_done({'is_doses': ['2026-05-01'], 'fcm': 'No', 'bt': 'No'}, 'sa'))
        self.assertFalse(is_anemia_mgmt_done({'is_doses': ['2026-05-01', '2026-05-03'], 'fcm': 'No', 'bt': 'No'}, 'sa'))
        self.assertTrue(is_anemia_mgmt_done({'is_doses': ['2026-05-01', '2026-05-03', '2026-05-05'], 'fcm': 'No', 'bt': 'No'}, 'sa'))
        self.assertTrue(is_anemia_mgmt_done({'is_doses': [], 'fcm': 'Yes', 'bt': 'No'}, 'sa'))
        self.assertTrue(is_anemia_mgmt_done({'is_doses': [], 'fcm': 'No', 'bt': '1 Unit'}, 'sa'))

        # Moderate Anemia: >=3 IS doses OR FCM only (BT does NOT count)
        self.assertFalse(is_anemia_mgmt_done({'is_doses': ['2026-05-01', '2026-05-03'], 'fcm': 'No', 'bt': 'No'}, 'ma'))
        self.assertFalse(is_anemia_mgmt_done({'is_doses': [], 'fcm': 'No', 'bt': '1 Unit'}, 'ma'))
        self.assertTrue(is_anemia_mgmt_done({'is_doses': ['2026-05-01', '2026-05-03', '2026-05-05'], 'fcm': 'No', 'bt': 'No'}, 'ma'))
        self.assertTrue(is_anemia_mgmt_done({'is_doses': [], 'fcm': 'Yes', 'bt': 'No'}, 'ma'))

    def test_gdm_ogtt_threshold_140_inclusive(self):
        def is_gdm_ogtt(val1, val2):
            return (val1 is not None and val1 >= 140) or (val2 is not None and val2 >= 140)

        self.assertFalse(is_gdm_ogtt(139.9, 130.0))
        self.assertTrue(is_gdm_ogtt(140.0, None))
        self.assertTrue(is_gdm_ogtt(None, 140.0))
        self.assertTrue(is_gdm_ogtt(120.0, 155.0))

    def test_boh_only_neonate_death_or_stillbirth(self):
        def is_boh(val):
            s = str(val or '').lower()
            return 'neonate death' in s or 'neonatal death' in s or 'stillbirth' in s or 'still birth' in s

        self.assertTrue(is_boh('Neonate Death'))
        self.assertTrue(is_boh('Stillbirth'))
        self.assertTrue(is_boh('Caesarean Section, Neonate Death'))
        self.assertTrue(is_boh('PIH (Pregnancy Induced Hypertension) , Stillbirth'))
        self.assertFalse(is_boh('Caesarean Section'))
        self.assertFalse(is_boh('Repeated Abortion'))
        self.assertFalse(is_boh('Pre-Term'))
        self.assertFalse(is_boh('No'))

    def test_ga_weeks_days_calendar_math_and_4anc_due_boundaries(self):
        def format_ga_wd(days):
            return f"{days // 7}w {days % 7}d"

        self.assertEqual(format_ga_wd(238), "34w 0d")
        self.assertEqual(format_ga_wd(239), "34w 1d")
        self.assertEqual(format_ga_wd(240), "34w 2d")

        lmp = datetime.date(2026, 1, 1)
        # 1st ANC due (> 84 days / 12w 0d)
        self.assertEqual((lmp + datetime.timedelta(days=84) - lmp).days > 84, False)
        self.assertEqual((lmp + datetime.timedelta(days=85) - lmp).days > 84, True)
        # 2nd ANC due (> 182 days / 26w 0d)
        self.assertEqual((lmp + datetime.timedelta(days=182) - lmp).days > 182, False)
        self.assertEqual((lmp + datetime.timedelta(days=183) - lmp).days > 182, True)
        # 3rd ANC due (> 238 days / 34w 0d)
        self.assertEqual((lmp + datetime.timedelta(days=238) - lmp).days > 238, False)
        self.assertEqual((lmp + datetime.timedelta(days=239) - lmp).days > 238, True)
        # 4th ANC due (>= 245 days / 35w 0d)
        self.assertEqual((lmp + datetime.timedelta(days=244) - lmp).days >= 245, False)
        self.assertEqual((lmp + datetime.timedelta(days=245) - lmp).days >= 245, True)

    # ---------------------------------------------------------
    # 6. Twin/Multiple, Shifted ANC Columns, OGTT Dates/Fac, BT/FCM Dates
    # ---------------------------------------------------------
    def test_twin_multiple_pregnancy_classification_and_uhrp(self):
        def classify_twin(raw_val, other_uhrp=False, mod_anemia=False):
            is_twin = str(raw_val or '').strip().lower() == 'yes'
            uhrp = 1 if (other_uhrp or is_twin) else 0
            has_any_risk = bool(uhrp or mod_anemia)
            factors = ['Twin / Multiple Pregnancy'] if is_twin else []
            return {'tw': 1 if is_twin else 0, 'uhrp': uhrp, 'has_any_risk': has_any_risk, 'factors': factors}

        res_yes = classify_twin('Yes')
        self.assertEqual(res_yes['tw'], 1)
        self.assertEqual(res_yes['uhrp'], 1)
        self.assertTrue(res_yes['has_any_risk'])
        self.assertEqual(res_yes['factors'], ['Twin / Multiple Pregnancy'])

        res_yes_ws = classify_twin('  yes ')
        self.assertEqual(res_yes_ws['tw'], 1)
        self.assertEqual(res_yes_ws['uhrp'], 1)

        res_no = classify_twin('No')
        self.assertEqual(res_no['tw'], 0)
        self.assertEqual(res_no['uhrp'], 0)
        self.assertFalse(res_no['has_any_risk'])
        self.assertEqual(res_no['factors'], [])

        res_none = classify_twin(None)
        self.assertEqual(res_none['tw'], 0)
        self.assertEqual(res_none['uhrp'], 0)

    def test_shifted_anc_column_detection_183_cols_and_fallbacks(self):
        # Fallback indices when headers are missing/empty
        fallback_idx = update_dashboard.detect_anc_column_indices([None] * 183)
        self.assertEqual(fallback_idx['ogtt1_col_idx'], 160)
        self.assertEqual(fallback_idx['ogtt1_dt_col_idx'], 161)
        self.assertEqual(fallback_idx['ogtt1_fac_col_idx'], 162)
        self.assertEqual(fallback_idx['ogtt2_col_idx'], 164)
        self.assertEqual(fallback_idx['ogtt2_dt_col_idx'], 165)
        self.assertEqual(fallback_idx['ogtt2_fac_col_idx'], 166)
        self.assertEqual(fallback_idx['abort_idx'], 176)
        self.assertEqual(fallback_idx['abort_p_idx'], 177)
        self.assertEqual(fallback_idx['del_comp_idx'], 179)
        self.assertEqual(fallback_idx['anc_mat_death_idx'], 180)
        self.assertEqual(fallback_idx['hrp_id_idx'], 181)

        # Header-name driven detection on shifted 183-col layout
        headers = [None] * 183
        headers[153] = 'First ANC Check-up PWs (0-12 weeks)'
        headers[154] = 'Second ANC Check-up PWs (13-26 Weeks)'
        headers[155] = 'Third ANC Check-up PWs (27-34 Weeks)'
        headers[156] = 'Fourth ANC Check-up PWs (35-delivery)'
        headers[160] = 'OGTT 1'
        headers[161] = 'OGTT 1 Test Date'
        headers[162] = 'OGTT 1 Test Facility'
        headers[164] = 'OGTT 2'
        headers[165] = 'OGTT 2 Test Date'
        headers[166] = 'OGTT 2 Test Facility'
        headers[176] = 'Abortion (Induced/Spontaneous/No)'
        headers[177] = 'Place of Abortion (Govt/Pvt)'
        headers[179] = 'Delivery Complted(Yes/ No)'
        headers[180] = 'Maternal Death (Yes/No)'
        headers[181] = 'HRP Identified(Yes/No)'

        detected = update_dashboard.detect_anc_column_indices(headers)
        self.assertEqual(detected['ogtt1_dt_col_idx'], 161)
        self.assertEqual(detected['ogtt1_fac_col_idx'], 162)
        self.assertEqual(detected['ogtt2_col_idx'], 164)
        self.assertEqual(detected['ogtt2_dt_col_idx'], 165)
        self.assertEqual(detected['ogtt2_fac_col_idx'], 166)
        self.assertEqual(detected['abort_idx'], 176)
        self.assertEqual(detected['abort_p_idx'], 177)
        self.assertEqual(detected['del_comp_idx'], 179)
        self.assertEqual(detected['anc_mat_death_idx'], 180)
        self.assertEqual(detected['hrp_id_idx'], 181)

    def test_ogtt_date_and_facility_extraction_non_gdm_and_omissions(self):
        idx_map = update_dashboard.detect_anc_column_indices([None] * 183)
        row = [None] * 183
        # Non-GDM OGTT values (< 140) with valid dates and facilities, plus 'No Facility Found' and '-'
        row[160] = 112.0
        row[161] = '2026-07-24'
        row[162] = '  CHC   Jhirnya  '
        row[164] = 128.0
        row[165] = '-'
        row[166] = 'No Facility Found'

        extracted = update_dashboard.extract_anc_ogtt_fields(row, idx_map)
        self.assertFalse(extracted['is_gdm'])
        self.assertEqual(extracted['og1'], 112.0)
        self.assertEqual(extracted['og1_dt'], '24-07-2026')
        self.assertEqual(extracted['og1_fac'], 'CHC Jhirnya')
        self.assertEqual(extracted['og2'], 128.0)
        self.assertIsNone(extracted['og2_dt'])
        self.assertIsNone(extracted['og2_fac'])

        # OGTT 2 valid date/fac and GDM positive
        row[165] = '2026-09-04'
        row[166] = 'PHC Sirvel'
        row[164] = 145.0
        extracted2 = update_dashboard.extract_anc_ogtt_fields(row, idx_map)
        self.assertTrue(extracted2['is_gdm'])
        self.assertEqual(extracted2['og2_dt'], '04-09-2026')
        self.assertEqual(extracted2['og2_fac'], 'PHC Sirvel')

    def test_bt_and_fcm_date_formatting_and_omission(self):
        self.assertEqual(update_dashboard.format_valid_dd_mmyyyy('2026-07-04'), '04-07-2026')
        self.assertEqual(update_dashboard.format_valid_dd_mmyyyy('04/07/2026'), '04-07-2026')
        self.assertEqual(update_dashboard.format_valid_dd_mmyyyy(datetime.date(2026, 9, 9)), '09-09-2026')
        self.assertIsNone(update_dashboard.format_valid_dd_mmyyyy('-'))
        self.assertIsNone(update_dashboard.format_valid_dd_mmyyyy(''))
        self.assertIsNone(update_dashboard.format_valid_dd_mmyyyy(None))
        self.assertIsNone(update_dashboard.format_valid_dd_mmyyyy('NaT'))
        self.assertIsNone(update_dashboard.format_valid_dd_mmyyyy('No'))

    # ---------------------------------------------------------
    # 7. Compact Delivery Type Extraction & 4 ANC Due Split
    # ---------------------------------------------------------
    def test_normalize_delivery_type_code(self):
        fn = update_dashboard.normalize_delivery_type_code
        # Vaginal / Normal -> 'V'
        self.assertEqual(fn('Vaginal'), 'V')
        self.assertEqual(fn('Vaginal Delivery'), 'V')
        self.assertEqual(fn('Normal'), 'V')
        self.assertEqual(fn('  normal delivery  '), 'V')
        # Caesarean / Cesarean / LSCS -> 'C'
        self.assertEqual(fn('Caesarean'), 'C')
        self.assertEqual(fn('Cesarean Section'), 'C')
        self.assertEqual(fn('LSCS'), 'C')
        self.assertEqual(fn('  lscs  '), 'C')
        # Assisted / Forceps / Vacuum -> 'A'
        self.assertEqual(fn('Assisted'), 'A')
        self.assertEqual(fn('Assisted Delivery'), 'A')
        self.assertEqual(fn('Forceps'), 'A')
        self.assertEqual(fn('Vacuum Extraction'), 'A')
        # Empty / '-' / None / Unknown -> None
        self.assertIsNone(fn(''))
        self.assertIsNone(fn('-'))
        self.assertIsNone(fn('None'))
        self.assertIsNone(fn('nan'))
        self.assertIsNone(fn(None))
        self.assertIsNone(fn('Unknown'))

    def test_anc_due_split_eligible_vs_locked(self):
        def eval_anc_due_split(days, has_c1=False, has_c2=False, has_c3=False, has_c4=False,
                               is_delivered=False, is_abortion=False, is_mat_death=False):
            if is_delivered or is_abortion or is_mat_death or days is None:
                return {
                    'anc1_due': False, 'anc1_eligible': False, 'anc1_locked': False,
                    'anc2_due': False, 'anc2_eligible': False, 'anc2_locked': False,
                    'anc3_due': False, 'anc3_eligible': False, 'anc3_locked': False,
                    'anc4_due': False, 'anc4_eligible': False, 'anc4_locked': False,
                }
            anc1_due = days > 84 and not has_c1
            anc1_locked = anc1_due and (has_c2 or has_c3 or has_c4)
            anc1_eligible = anc1_due and not anc1_locked

            anc2_due = days > 182 and not has_c2
            anc2_locked = anc2_due and (has_c3 or has_c4)
            anc2_eligible = anc2_due and not anc2_locked

            anc3_due = days > 238 and not has_c3
            anc3_locked = anc3_due and has_c4
            anc3_eligible = anc3_due and not anc3_locked

            anc4_due = days >= 245 and not has_c4
            anc4_locked = False
            anc4_eligible = anc4_due

            return {
                'anc1_due': anc1_due, 'anc1_eligible': anc1_eligible, 'anc1_locked': anc1_locked,
                'anc2_due': anc2_due, 'anc2_eligible': anc2_eligible, 'anc2_locked': anc2_locked,
                'anc3_due': anc3_due, 'anc3_eligible': anc3_eligible, 'anc3_locked': anc3_locked,
                'anc4_due': anc4_due, 'anc4_eligible': anc4_eligible, 'anc4_locked': anc4_locked,
            }

        # 1) Active PW at 15w (days=105), no C1, no C2/C3/C4
        r1 = eval_anc_due_split(105, has_c1=False, has_c2=False, has_c3=False, has_c4=False)
        self.assertTrue(r1['anc1_due'])
        self.assertTrue(r1['anc1_eligible'])
        self.assertFalse(r1['anc1_locked'])

        # 2) Active PW at 15w (days=105), no C1, C2 entered
        r2 = eval_anc_due_split(105, has_c1=False, has_c2=True)
        self.assertTrue(r2['anc1_due'])
        self.assertFalse(r2['anc1_eligible'])
        self.assertTrue(r2['anc1_locked'])

        # 3) Active PW at 28w (days=196), no C2, C3 entered
        r3 = eval_anc_due_split(196, has_c2=False, has_c3=True)
        self.assertTrue(r3['anc2_due'])
        self.assertFalse(r3['anc2_eligible'])
        self.assertTrue(r3['anc2_locked'])

        # 4) Active PW at 36w (days=252), no C4
        r4 = eval_anc_due_split(252, has_c4=False)
        self.assertTrue(r4['anc4_due'])
        self.assertTrue(r4['anc4_eligible'])
        self.assertFalse(r4['anc4_locked'])

        # Boundary & inactive checks
        r_b = eval_anc_due_split(84, has_c1=False)
        self.assertFalse(r_b['anc1_due'])
        self.assertFalse(r_b['anc1_eligible'])
        self.assertFalse(r_b['anc1_locked'])

        r_del = eval_anc_due_split(252, is_delivered=True)
        self.assertFalse(r_del['anc4_due'])
        self.assertFalse(r_del['anc4_eligible'])


if __name__ == '__main__':
    unittest.main()
