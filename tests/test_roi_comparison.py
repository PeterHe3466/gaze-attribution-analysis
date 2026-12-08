"""Independent mapping, missingness and resampling examples for ROI restoration."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pandas as pd

from gaze_pipeline.configuration import load_config, without_descriptions
from gaze_pipeline.spatial_roi import extract_spatial
from gaze_pipeline.proportions import calculate_proportions
from gaze_pipeline.group_event_comparison import (participant_tables, calculate_comparisons,
    permutation_comparison, holm_adjust, extract_group_event_comparison)
from main import merge_features

ROOT = Path(__file__).resolve().parents[1]
CONFIG = without_descriptions(json.loads((ROOT/'config.json').read_text(encoding='utf-8')))
RULES = CONFIG['rules']
SETTINGS = dict(permutation_resamples=99, bootstrap_resamples=50, random_seed=37, alpha=.05)


def spatial_example(folder, *, first_pair_outside_tracks=False):
    trials, metadata = [], {}
    for number, (side,event) in enumerate([('Left','New'),('Left','Old'),('Right','New'),('Right','Old')],1):
        trial = f'Test{number}'
        stimulus = f'Con-{side}-{event}.mp4'
        path = folder/f'001_Gaze_{trial}.csv'
        y = .3 if first_pair_outside_tracks and number <= 2 else .8
        pd.DataFrame(dict(frame_time=[7000.,8000.,10000.,13000.,13200.,13400.,13600.],
                          frame_no=range(7), filtered_gaze_pos_x=.7, filtered_gaze_pos_y=y,
                          **{'Screen-Space_pupil':4.},stimulus_file=stimulus,trial_label='Gaze_'+trial,
                          subject_code=1)).to_csv(path,index=False)
        trials.append(dict(participant_id='8mo_P001',participant='P001',age_months=8,condition='Con',
                           side=side,event=event,trial=trial,pair_number=(number+1)//2,source=str(path),
                           expected_stimulus=stimulus,validation_pass=True,validation_ratio=1.,
                           total_pair_retained=True,total_status='valid',analysis_end_ms=13600.,
                           stop_reason='recording_end',total_s=.6,raw_total_ms=600.))
        metadata[('8mo_P001',trial)] = dict(segments=[(13000.,13600.)],stop=13600.)
    people = pd.DataFrame([dict(participant_id='8mo_P001',age_months=8,condition='CON',group='8mo_CON',
                                order_number=1,test_sequence='NONO',valid_pair_count=2,pair1_valid=1,pair2_valid=1)])
    return extract_spatial(pd.DataFrame(trials),people,metadata,RULES,folder)


def proportion_people():
    rows=[]
    for group,age,condition,new,old in [('8mo_CON',8,'CON',[.1,.2],[.2,.3]),
                                       ('12mo_CON',12,'CON',[.5,.6],[.4,.5]),
                                       ('12mo_INT',12,'INT',[.9,1.],[.5,.6])]:
        for i in range(2):
            row=dict(participant_id=f'{group}_{i}',age_months=age,condition=condition,group=group,
                     proportion_valid_pair_count=1)
            for label,value in [('newgoal',new[i]),('oldgoal',old[i])]:
                row[f'totalpairs_{label}_ball_prop']=value
                row[f'totalpairs_{label}_empty_prop']=1-value
                row[f'pair1_{label}_ball_prop']=value
                row[f'pair2_{label}_ball_prop']=np.nan
            rows.append(row)
    return pd.DataFrame(rows)


class RestoredROITests(unittest.TestCase):
    def temporary(self):
        directory=ROOT/'.test-tmp'
        directory.mkdir(exist_ok=True)
        return tempfile.TemporaryDirectory(dir=directory)

    def test_ball_side_follows_both_event_and_old_side(self):
        with self.temporary() as temporary:
            folder=Path(temporary)
            trials,people=spatial_example(folder)
            wide,ratios,_=calculate_proportions(trials,people,'roi_total')
            self.assertEqual(ratios.ball_prop.tolist(),[1.,0.,0.,1.])
            self.assertEqual(ratios.empty_prop.tolist(),[0.,1.,1.,0.])
            self.assertAlmostEqual(wide.iloc[0].totalpairs_newgoal_ball_prop,.5)
            self.assertAlmostEqual(wide.iloc[0].totalpairs_oldgoal_ball_prop,.5)
            self.assertEqual(wide.iloc[0].pair1_oldgoal_ball_prop,0.)
            self.assertTrue(np.isnan(wide.iloc[0].pair1_oldgoal_ball_prop_log10))
            self.assertEqual(wide.iloc[0].proportion_valid_pair_count,2)

    def test_zero_track_denominator_cannot_be_bypassed_using_pair2(self):
        with self.temporary() as temporary:
            trials,people=spatial_example(Path(temporary),first_pair_outside_tracks=True)
            wide,_,_=calculate_proportions(trials,people,'roi_total')
            self.assertEqual(people.iloc[0].valid_pair_count,2)
            self.assertEqual(wide.iloc[0].proportion_valid_pair_count,0)
            self.assertTrue(np.isnan(wide.iloc[0].totalpairs_newgoal_ball_prop))
            subjects,events=participant_tables(wide)
            self.assertTrue(subjects.New.isna().all())
            self.assertTrue(events.ball_proportion.isna().all())
            self.assertEqual(len(events),2)

    def test_holm_matches_hand_calculation_and_preserves_unavailable_tests(self):
        np.testing.assert_allclose(holm_adjust([.01,.04,.03]),[.03,.06,.06])
        np.testing.assert_allclose(holm_adjust([.01,.04,.03,np.nan]),[.04,.09,.09,np.nan],equal_nan=True)

    def test_exact_small_permutation_and_constant_data(self):
        result=permutation_comparison([np.array([0.,0.]),np.array([1.,1.])],SETTINGS,'exact')
        self.assertAlmostEqual(result['p_raw'],2/6)
        self.assertTrue(result['exact'])
        self.assertEqual(result['permutations_used'],6)
        constant=permutation_comparison([np.array([.5,.5]),np.array([.5,.5])],SETTINGS,'equal',omnibus=True)
        self.assertEqual(constant['p_raw'],1.)

    def test_event_pairing_and_row_order_are_preserved(self):
        original=proportion_people()
        before=original.copy(deep=True)
        subjects,events=participant_tables(original)
        summary,tests,groups=calculate_comparisons(subjects,SETTINGS)
        self.assertEqual(groups,['8mo_CON','12mo_CON','12mo_INT'])
        self.assertEqual(len(events),12)
        self.assertEqual(len(tests),6)
        self.assertEqual(tests.comparison_family_size.tolist(),[4,4,4,4,2,2])
        np.testing.assert_array_equal(tests.p_reported,tests.p_raw)
        self.assertTrue(tests.p_adjusted.isna().all())
        delta=summary[summary.group.eq('12mo_INT') & summary.outcome.eq('New_minus_Old')].iloc[0]
        self.assertAlmostEqual(delta['mean'],40.)
        shuffled,_=participant_tables(original.sample(frac=1,random_state=4))
        again,again_tests,_=calculate_comparisons(shuffled,SETTINGS)
        pd.testing.assert_frame_equal(summary,again)
        pd.testing.assert_frame_equal(tests,again_tests)
        pd.testing.assert_frame_equal(original,before)

    def test_missing_group_outcomes_are_not_silently_removed(self):
        data=proportion_people()
        mask=data.group.eq('12mo_INT')
        data.loc[mask,'proportion_valid_pair_count']=0
        for column in [c for c in data if c.endswith('_prop')]:
            data.loc[mask,column]=np.nan
        subjects,events=participant_tables(data)
        summary,tests,_=calculate_comparisons(subjects,SETTINGS)
        self.assertEqual(len(subjects),6)
        self.assertEqual(int(events.ball_proportion.isna().sum()),4)
        self.assertTrue(summary.loc[summary.group.eq('12mo_INT'),'n_available'].eq(0).all())
        self.assertTrue(tests.loc[tests.contrast_name.eq('12mo_condition'),'p_raw'].isna().all())
        self.assertTrue(tests.loc[tests.contrast_name.eq('CON_age'),'p_raw'].notna().all())
        self.assertEqual(len(tests),6)

    def test_feature_merges_keep_original_columns_and_reject_collisions(self):
        original=pd.DataFrame(dict(participant_id=['p1','p2'],total_s=[1.,2.]))
        new=pd.DataFrame(dict(participant_id=['p2','p1'],ball_prop=[.2,.8]))
        merged,columns=merge_features(original,new,['participant_id'],'roi_')
        self.assertEqual(columns,['roi_ball_prop'])
        pd.testing.assert_frame_equal(merged[original.columns],original)
        self.assertEqual(merged.roi_ball_prop.tolist(),[.8,.2])
        with self.assertRaises(ValueError):
            merge_features(original,new.iloc[:1],['participant_id'],'roi_')
        with self.assertRaises(ValueError):
            merge_features(merged,new,['participant_id'],'roi_')

    def test_comparison_configuration_legacy_defaults_and_validation(self):
        raw=json.loads((ROOT/'config.json').read_text(encoding='utf-8'))
        paths=dict(data_root=ROOT.parent/'data_pre',order_file=ROOT.parent/'data_pre/Gaze-Order.xlsx',output_root=ROOT.parent/'outputs')
        with self.temporary() as temporary:
            path=Path(temporary)/'settings.json'
            legacy=deepcopy(raw)
            del legacy['comparison']
            path.write_text(json.dumps(legacy),encoding='utf-8')
            _,resolved=load_config(path,ROOT,paths=paths)
            self.assertEqual(resolved['comparison']['random_seed'],20261208)
            bad=deepcopy(raw)
            bad['comparison']['permutation_resamples']=0
            path.write_text(json.dumps(bad),encoding='utf-8')
            with self.assertRaises(ValueError): load_config(path,ROOT,paths=paths)
            bad=deepcopy(raw)
            bad['rules']['proportion_denominators']=['screen_total']
            path.write_text(json.dumps(bad),encoding='utf-8')
            with self.assertRaises(ValueError): load_config(path,ROOT,paths=paths)

    def test_complete_comparison_exports_methods_and_figure(self):
        with self.temporary() as temporary:
            output=Path(temporary)
            summary=extract_group_event_comparison(proportion_people(),SETTINGS,output)
            self.assertEqual(summary['participants_available'],6)
            self.assertEqual(summary['specified_test_count'],6)
            self.assertEqual(summary['event_comparison_count'],4)
            self.assertEqual(summary['p_value_adjustment'],'none')
            self.assertTrue(summary['verification']['passed'])
            self.assertTrue((output/'object_roi_group_event.png').is_file())
            self.assertTrue((output/'comparison_report.md').is_file())
            self.assertTrue((output/'methods.json').is_file())

    def test_only_specified_comparisons_and_direction_are_reported(self):
        subjects,_=participant_tables(proportion_people())
        _,tests,_=calculate_comparisons(subjects,SETTINGS)
        self.assertEqual(set(tests.contrast_name),{'CON_age','12mo_condition'})
        self.assertFalse(((tests.group_a.eq('8mo_CON') & tests.group_b.eq('12mo_INT')) |
                          (tests.group_b.eq('8mo_CON') & tests.group_a.eq('12mo_INT'))).any())
        age=tests[tests.test_id.eq('CON_age:New')].iloc[0]
        self.assertEqual((age.group_a,age.group_b),('12mo_CON','8mo_CON'))
        self.assertAlmostEqual(age.effect_pp,40.)
        key='pairwise:New:8mo_CON:12mo_CON'
        old=permutation_comparison([np.array([.1,.2]),np.array([.5,.6])],SETTINGS,key)
        self.assertEqual(age.p_raw,old['p_raw'])
        self.assertEqual(age.rng_key,key)
        self.assertLess(age.effect_ci_low_pp,age.effect_pp)
        self.assertGreater(age.effect_ci_high_pp,age.effect_pp)

    def test_optional_holm_is_scoped_and_does_not_change_raw_pvalues(self):
        subjects,_=participant_tables(proportion_people())
        _,raw,_=calculate_comparisons(subjects,SETTINGS)
        _,adjusted,_=calculate_comparisons(subjects,{**SETTINGS,'p_value_adjustment':'holm'})
        np.testing.assert_array_equal(raw.p_raw,adjusted.p_raw)
        np.testing.assert_allclose(adjusted.p_reported.iloc[:4],holm_adjust(raw.p_raw.iloc[:4]))
        np.testing.assert_allclose(adjusted.p_reported.iloc[4:],holm_adjust(raw.p_raw.iloc[4:]))

    def test_absent_requested_groups_are_explicitly_unassessed(self):
        data=proportion_people()
        subjects,_=participant_tables(data[data.group.eq('8mo_CON')])
        _,tests,_=calculate_comparisons(subjects,SETTINGS)
        self.assertEqual(len(tests),6)
        self.assertTrue(tests.p_reported.isna().all())
        self.assertTrue(tests.status.eq('not_assessed_missing_group').all())


if __name__=='__main__':
    unittest.main()
