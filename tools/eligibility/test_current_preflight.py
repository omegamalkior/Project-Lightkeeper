"""Independent synthetic current-only regression. No client, game payload or legacy fixture. -AA"""
import hashlib
import sys
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from current_preflight import File, SetEvidence, compare, validate_packages, Incomplete


def ident(data):
    return len(data), hashlib.sha256(data).hexdigest()


def record(slot, kind, pair=''):
    return File(slot, kind, *ident(slot.encode('ascii')), pair)


def group():
    common = dict(versionCode=987654321, package='com.netease.g108na', duplicates=0, engine_x86_64=False, abis=[])
    def row(name, **kw):
        length, digest = ident(name.encode('ascii'))
        return dict(manifest={**common,**kw},bytes=length,sha256=digest,receipt_match=True)
    return {
        'base.apk':row('base.apk',versionName='fixture',stamp_source='Google Play',
                       stamp_type='STAMP_TYPE_DISTRIBUTION_APK',requiredSplitTypes='arch,display'),
        'cpu.apk':row('cpu.apk',split='cpu',abis=['x86_64'],engine_x86_64=True,splitTypes='arch'),
        'dpi.apk':row('dpi.apk',split='dpi',splitTypes='display'),
        'extra.apk':row('extra.apk',split='extra',requires=['cpu'])}


def manifest():
    # One reviewed synthetic selection, no date or production version mapping.
    files = (record('base.apk','application'),record('cpu.apk','split'),record('dpi.apk','split'),
             record('extra.apk','split'),record('version','package_record'),record('fix','hotfix'),
             record('catalog','catalog'),record('update.list','patch_list'),record('sum','list_checksum'),
             record('map','manifest'),record('one.idx','index','one'),record('one.pak','pack','one'),
             record('two.idx','index','two'),record('two.pak','pack','two'))
    return SetEvidence('com.netease.g108na','fixture',987654321,'Android','x86_64','Google Play',
                       'fixture-region','fixture-device','fixture-engine','fixture-fix','fixture-content',
                       files,(('one',1,2),('two',0,7)))


class CurrentChecks(unittest.TestCase):
    def setUp(self):
        self.candidate = validate_packages(group())
        self.expect = manifest()
        self.actual = manifest()

    def check(self, change=None, overlay=()):
        return compare(self.expect, change if change else self.actual, overlay, self.candidate)

    def test_bound_exact_complete_control(self):
        self.assertEqual(self.check(),14)
        self.assertEqual(self.check(overlay=(self.actual.files[-1],)),14)

    def test_missing_authority_even_with_consistent_receipts(self):
        for fake in (None,):
            with self.assertRaisesRegex(Incomplete,'authoritative'):
                compare(fake,self.actual,(),self.candidate)

    def test_unknown_region_generation_and_selection(self):
        for key in ('region','selection','hotfix','generation','engine'):
            with self.subTest(key=key), self.assertRaisesRegex(Incomplete,'missing'):
                compare(replace(self.expect,**{key:'unknown'}),self.actual,(),self.candidate)

    def test_missing_installed_inventory(self):
        with self.assertRaisesRegex(Incomplete,'no matching installed'):
            compare(self.expect,None,(),self.candidate)

    def test_stale_mixed_selection(self):
        for key in ('platform','abi','distribution','region','generation','hotfix','selection','package','engine','name','code'):
            with self.subTest(change=key), self.assertRaisesRegex(Incomplete,'installed mismatch'):
                self.check(replace(self.actual,**{key:'other' if key!='code' else 200}))

    def test_uninspected_empty_and_shadowed_overlay(self):
        with self.assertRaisesRegex(Incomplete,'not inspected'):
            self.check(overlay=None)
        for f in (record('NewPackageTag','marker'),record('unknown','addon'),
                  replace(self.actual.files[-2],sha256='b'*64),
                  replace(self.actual.files[-1],size=1)):
            with self.subTest(kind=f.kind), self.assertRaisesRegex(Incomplete,'overlay'):
                self.check(overlay=(f,))

    def test_every_member_missing_empty_or_same_size_changed(self):
        all_files=self.actual.files
        for i,f in enumerate(all_files):
            for altered in ((),(replace(f,size=0),),(replace(f,sha256='a'*64),)):
                with self.subTest(slot=i,mode=len(altered)),self.assertRaises(Incomplete):
                    self.check(replace(self.actual,files=all_files[:i]+altered+all_files[i+1:]))

    def test_duplicate_alias_and_unsafe_path(self):
        for key in ('ONE.PAK','../alias','c:/extra','extra.','/abs','illegal//sep'):
            with self.subTest(key=key),self.assertRaises(Incomplete):
                self.check(replace(self.actual,files=self.actual.files+(record(key,'other'),)))

    def test_extraneous_content(self):
        with self.assertRaisesRegex(Incomplete,'extra eligible'):
            self.check(replace(self.actual,files=self.actual.files+(record('surplus','other'),)))

    def test_ranges_and_index_consistency(self):
        for spans in ((),(('one',0,1),), (('one',1,2),('two',1,7)), (('one',-1,2),('two',0,7)),
                      (('one',0,2),('two',0,7)), (('one',1,2),('two',True,1))):
            with self.subTest(spans=spans),self.assertRaises(Incomplete):
                self.check(replace(self.actual,spans=spans))
        change = self.actual.files[:-2]+(replace(self.actual.files[-2],pair='other'),self.actual.files[-1])
        with self.assertRaisesRegex(Incomplete,'unpaired'):
            self.check(replace(self.actual,files=change))

    def test_candidate_packages_match_selected_files(self):
        del self.candidate['packages']['extra.apk']
        with self.assertRaisesRegex(Incomplete,'required package'):
            self.check()

    def test_build_abi_density_and_dependency(self):
        for slot,key,value in (('cpu.apk','versionCode',200),('cpu.apk','package','other'),
                               ('dpi.apk','splitTypes','wrong'),('dpi.apk','split','cpu'),
                               ('extra.apk','requires',['unknown']),('cpu.apk','engine_x86_64',False),
                               ('base.apk','stamp_source','other'),('extra.apk','duplicates',1)):
            rows=group()
            rows[slot]['manifest'][key]=value
            with self.subTest(slot=slot,field=key),self.assertRaises(Incomplete):
                validate_packages(rows)

    def test_untrusted_or_bad_local_receipt(self):
        rows=group()
        rows['base.apk']['receipt_match']=False
        with self.assertRaisesRegex(Incomplete,'checksum'):
            validate_packages(rows)



    def test_gate_holds_with_a_date_a_label_or_missing_binding(self):
        from current_preflight import assess
        doc = dict(publisher_binding_available=True, newest_supported_build=self.expect.code,
                   notice='publisher maintenance', eligible_region=self.expect.region)
        result=assess(doc,self.candidate,self.expect,self.actual,())
        self.assertEqual(result['decision'],'HOLD')
        self.assertIn('matching_current_hotfix',result['missing_publisher_fields'])

    def test_selected_splits_cover_platform_and_feature_dependencies(self):
        for missing in ('cpu.apk','dpi.apk'):
            short=replace(self.expect,files=tuple(f for f in self.expect.files if f.name!=missing))
            with self.subTest(name=missing),self.assertRaisesRegex(Incomplete,'selected packages'):
                compare(short,short,(),self.candidate)
        rows=group()
        rows['extra.apk']['manifest']['requires']=['optional']
        from copy import deepcopy
        rows['optional.apk']=deepcopy(rows['extra.apk'])
        rows['optional.apk']['manifest']={'package':self.expect.package,'versionCode':self.expect.code,
            'duplicates':0,'split':'optional','abis':[],'engine_x86_64':False}
        with self.assertRaisesRegex(Incomplete,'split dependency'):
            compare(self.expect,self.actual,(),validate_packages(rows))

    def test_review_and_observations_must_agree(self):
        from current_preflight import assess
        proof={f.name:[f.size,f.sha256] for f in self.expect.files}
        doc = dict(publisher_binding_available=True, newest_supported_build=self.expect.code,
                   eligible_region=self.expect.region, matching_current_engine=self.expect.engine,
                   matching_current_generation=self.expect.generation, matching_current_hotfix=self.expect.hotfix,
                   publisher_eligible_inventory=proof)
        # A matching code and catalog without a reviewed platform are insufficient. -A
        self.assertEqual(assess(doc,self.candidate,self.expect,self.actual,())['decision'],'HOLD')
        doc['current_platform_selection'] = {k:getattr(self.expect,k) for k in
                                              ('platform','abi','package','distribution','selection')}
        self.assertEqual(assess(doc,self.candidate,self.expect,self.actual,())['decision'],'MATCHED_RECORDS_ONLY')
        for key in doc['current_platform_selection']:
            different=dict(doc['current_platform_selection'], **{key:'different'})
            with self.subTest(key=key), self.assertRaisesRegex(Incomplete,'publisher platform'):
                assess(dict(doc,current_platform_selection=different),self.candidate,self.expect,self.actual,())
        for broken in ({'catalog':None}, {'catalog':[1]}, ['bad']):
            with self.subTest(broken=broken), self.assertRaisesRegex(Incomplete,'invalid publisher'):
                assess(dict(doc,publisher_eligible_inventory=broken),self.candidate,self.expect,self.actual,())
        for field in ('newest_supported_build','eligible_region','matching_current_engine',
                      'matching_current_generation','matching_current_hotfix','publisher_eligible_inventory'):
            bad=dict(doc)
            bad[field]=None
            self.assertEqual(assess(bad,self.candidate,self.expect,self.actual,())['decision'],'HOLD')
        doc['publisher_binding_available']=False
        self.assertEqual(assess(doc,self.candidate,self.expect,self.actual,())['decision'],'HOLD')
        doc['publisher_binding_available']=True
        with self.assertRaisesRegex(Incomplete,'inconsistent publisher'):
            assess(dict(doc,eligible_region='different'),self.candidate,self.expect,self.actual,())
        del proof['one.idx']
        with self.assertRaisesRegex(Incomplete,'inconsistent reviewed'):
            assess(doc,self.candidate,self.expect,self.actual,())

class ReceiptChecks(unittest.TestCase):
    def setUp(self):
        self.proof = dict(verified=4,packages=4,ledger_entries=4,prior_sizes=4,
                          total_bytes=400,expected_bytes=400,version_code=987654321,x86_64=True,
                          differences=dict(missing=0,unexpected=0,no_size=0,no_hash=0,
                                           size_mismatch=0,hash_mismatch=0))
    def verify(self):
        from current_preflight import verify_peer
        verify_peer(self.proof,4,400,987654321)

    def test_all_zero_counters_pass(self):
        self.verify()

    def test_missing_negative_or_nonzero_counter(self):
        counters=self.proof['differences']
        for k in list(counters):
            for value in (-1,1,None,False):
                counters[k]=value
                with self.subTest(k=k,value=value),self.assertRaises(Incomplete):
                    self.verify()
            del counters[k]
            with self.assertRaises(Incomplete):
                self.verify()
            counters[k]=0

    def test_mismatched_receipt_totals(self):
        for k in ('verified','ledger_entries','packages','prior_sizes','expected_bytes',
                  'total_bytes','version_code','x86_64'):
            value=self.proof[k]
            self.proof[k]=0
            with self.subTest(k=k), self.assertRaises(Incomplete):
                self.verify()
            self.proof[k]=value

    def test_rejects_bool_as_int_and_malformed_containers(self):
        from current_preflight import assess, verify_peer
        for bad_rows in (None, [], ['base.apk'], {'base.apk': {}}, {'base.apk': {'manifest': []}}):
            with self.subTest(bad_rows=bad_rows), self.assertRaises(Incomplete):
                validate_packages(bad_rows)
        rows = group()
        rows['cpu.apk']['manifest']['duplicates'] = False
        with self.assertRaisesRegex(Incomplete, 'duplicate ZIP'):
            validate_packages(rows)
        rows = group()
        for r in rows.values():
            r['manifest']['versionCode'] = 1
        rows['cpu.apk']['manifest']['versionCode'] = True
        with self.assertRaisesRegex(Incomplete, 'crossed package'):
            validate_packages(rows)
        one = dict(verified=True, packages=1, ledger_entries=1, prior_sizes=1,
                   total_bytes=10, expected_bytes=10, version_code=1, x86_64=True,
                   differences=dict(missing=0, unexpected=0, no_size=0, no_hash=0, size_mismatch=0, hash_mismatch=0))
        with self.assertRaises(Incomplete):
            verify_peer(one, 1, 10, 1)
        for bad_peer in (None, [], {}):
            with self.subTest(bad_peer=bad_peer), self.assertRaises(Incomplete):
                verify_peer(bad_peer, 1, 10, 1)
        with self.assertRaises(Incomplete):
            assess(None, {}, None, None, ())

if __name__=='__main__':
    unittest.main()
