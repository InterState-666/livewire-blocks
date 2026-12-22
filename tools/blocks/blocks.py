#!/usr/bin/env python3
"""Version 2's block manifests: one JSON file per block, blocks/<family>/<block>.json (docs/BLOCKS.md).

  blocks.py controls <app>=<dump.json> ...   joins what each synth says of its blocks' controls into tools/blocks/controls.json
                                             (the dumps: <app>_blockviews --dump <file>, synths/ with -DO1_BLOCK_VIEWS=ON)
  blocks.py make                             writes blocks/**/*.json from that, apps/framework.json and docs/osc_benchmark.csv
  blocks.py faces <app>=<dump.json> ...      writes faces/**/*.json, each panel's layout, from the same dumps. (Only to start from
                                             today's panels again: the files are edited by hand after that)
  blocks.py table                            writes core/BlockFaces.inc, the layouts for the C++ pages, from faces/ and blocks/
  blocks.py template params|check <folder>   a block made from tools/block-template: its checks' tables, or its manifest and faces
  blocks.py check                            the manifests are whole, cover every parameter of v1 exactly once, and come out
                                             of `make` just as they are in the folder

SPDX-License-Identifier: MPL-2.0"""
import collections, csv, json, pathlib, re, sys, tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
CONTROLS = ROOT / 'tools/blocks/controls.json'
APPS = ['originone', 'orbital', 'centaur', 'oxide', 'equinox']
APP_OF = {'OriginOne': 'originone', 'Orbital-ONE': 'orbital', 'Centaur-One': 'centaur', 'Oxide-One': 'oxide', 'Equinox-ONE': 'equinox'}
FAMILIES = ['osc', 'source', 'engine', 'filter', 'shaper', 'mixer', 'util', 'mod', 'fx']
KINDS = ['audio', 'audio-mod', 'control', 'trigger']
VIEWS = ['classic', 'popout', 'side', 'knobs']


def load(p):
    return json.loads(pathlib.Path(p).read_text())


def slug(s):
    return re.sub(r'[^a-z0-9]+', '_', s.lower().replace('+', ' plus ').replace('>', ' to ')).strip('_')


def num(x):  # 0.300000012 (a float's) as 0.3, 2.0 as 2
    x = float(f'{x:.7g}')
    return int(x) if x == int(x) else x


# ---- controls: the synths' dumps, joined ---------------------------------------------------------------------------------
TYPED = {'osc.a': ('osc', 'oscA_type'), 'filter.filter1': ('filter', 'f1_type'), 'fx.1': ('fx', 'fx1_type')}


def controls(args):
    out = {'osc': {}, 'filter': {}, 'fx': {}}
    tables = load(ROOT / 'apps/framework.json')['tables']
    for a in args:
        app, path = a.split('=', 1)
        assert app in APPS, app
        for b in load(path):
            if b['id'] not in TYPED:
                continue
            fam, typ = TYPED[b['id']]
            for t in b['types']:
                name = tables[{'osc': 'oscTypes', 'filter': 'filterTypes', 'fx': 'fxKinds'}[fam]]['items'][t['number']].split(':')[-1]
                if name != t['type']:
                    continue  # (a removed type that this synth has no number for)
                cs = [c for c in t['controls'] if c['param'] != typ]
                for c in cs:
                    c['param'] = re.sub(r'^(oscA_|f1_|fx1_)', '', c['param'])
                    if 'choices' in c:
                        c['choices'] = [[re.sub(r' \(none picked yet\)$', '', n), num(v)] for n, v in c['choices']]
                e = out[fam].setdefault(str(t['number']), {'type': t['type'], 'faces': []})
                if t.get('hidden'):
                    e['hidden'] = True
                face = {'controls': cs}
                if 'defaults' in t:
                    face['defaults'] = {re.sub('^oscA_', '', k): num(v) for k, v in t['defaults'].items()}
                for k in ('knobs', 'mix', 'settings'):
                    if k in t:
                        face[k] = t[k]
                same = [f for f in e['faces'] if {k: v for k, v in f.items() if k != 'apps'} == face]
                if same:
                    same[0]['apps'].append(app)
                else:
                    e['faces'].append({'apps': [app], **face})
    out = {f: dict(sorted(v.items(), key=lambda kv: int(kv[0]))) for f, v in out.items()}
    CONTROLS.write_text(text(out))
    print({f: len(v) for f, v in out.items()}, CONTROLS.stat().st_size, 'bytes')


# ---- make ------------------------------------------------------------------------------------------------------------------
def strip_name(name, words):  # 'Osc A Pulse Width' as 'Pulse Width'
    for w in words:
        if name.lower().startswith(w.lower() + ' ') and not name[len(w) + 1].isdigit():  # (not 'DCO 1 Saw' as '1 Saw')
            return name[len(w) + 1:]
    return name


SPELLED = {'Pulse W': 'Pulse Width', 'Fm': 'FM', 'Vco': 'VCO', 'Rgb': 'RGB', 'Pwm': 'PWM', 'Ir': 'IR', 'Fb': 'Feedback', 'Feedb.': 'Feedback', '2Nd': '2nd', 'Res': 'Resonance',
           'Reso': 'Resonance', 'Reson': 'Resonance', 'Att': 'Attack', 'Pos': 'Position', 'Asym': 'Asymmetry', 'Sympath': 'Sympathetic', 'Sym': 'Symmetry', 'Drv': 'Drive',
           'Ctrl': 'Control', 'Amp': 'Amp', 'Mov': 'Movement', 'Sweep T': 'Sweep Time', 'C Ratio': 'Carrier Ratio', 'M Ratio': 'Modulator Ratio', 'C Shape': 'Carrier Shape',
           'M Shape': 'Modulator Shape', 'M Fine': 'Modulator Fine', 'M Feedback': 'Modulator Feedback'}


def spelled(label):  # a knob's label in full: 'PULSE W' as 'Pulse Width'
    if not label.isupper():
        return label
    t = label.title()
    t = SPELLED.get(t, ' '.join(SPELLED.get(w, w) for w in t.split(' ')))
    return re.sub(r' ?> ?', ' > ', t).strip() if not t.startswith('>') else 'To' + t[1:]


def param(src, pid, name, **more):
    p = {'id': pid, 'name': name, 'min': num(src['min']), 'max': num(src['max']), 'def': num(src['def'])}
    if num(src.get('skew', 1)) != 1:
        p['skew'] = num(src['skew'])
    p['type'] = src['type']
    if src.get('choices') and src['type'] != 'bool':
        p['choices'] = src['choices']
    p.update(more)
    return p


def own_choices(p, choices):  # a menu's own list: the numbers too, unless they run from 0
    p['choices'] = [c[0] for c in choices]
    vals = [c[1] for c in choices]
    p['type'] = 'choice'
    if vals != list(range(len(vals))):
        p['values'] = vals
    p['min'], p['max'] = min(vals), max(vals)
    if p['def'] not in vals:
        p['def'] = min(vals, key=lambda v: abs(v - p['def']))


class Maker:
    def __init__(self):
        fw = load(ROOT / 'apps/framework.json')
        self.P = collections.OrderedDict((p['id'], p) for p in fw['params'])
        self.T = {k: v['items'] for k, v in fw['tables'].items()}
        self.C = load(CONTROLS)
        self.cost_rows = list(csv.DictReader(open(ROOT / 'docs/osc_benchmark.csv')))
        self.blocks = collections.OrderedDict()

    def apps_of(self, v1):
        return self.P[v1].get('apps', APPS)

    def add(self, bid, name, scope, ports, params, v1, tags=(), **more):
        assert bid not in self.blocks, bid
        fam = bid.split('.')[0]
        b = collections.OrderedDict(schema='isvf.block', version=1, id=bid, blockVersion=1, name=name, family=fam, tags=list(tags), scope=scope,
                                    ports={'in': [dict(zip(('id', 'kind'), x)) for x in ports[0]], 'out': [dict(zip(('id', 'kind'), x)) for x in ports[1]]},
                                    params=params)
        for q in b['ports']['in'] + b['ports']['out']:
            if q['kind'] == 'audio':
                q['channels'] = 2
        for k in ('parts', 'settings', 'cost'):
            if more.get(k):
                b[k] = more.pop(k)
        b['faces'] = ['card', 'editor']
        b['views'] = VIEWS
        b['picture'] = more.pop('picture', bid)
        b['licence'] = more.pop('licence', 'MPL-2.0')
        b['credits'] = 'THIRD_PARTY.md'
        b.update({k: v for k, v in more.items() if v})
        b['v1'] = v1
        self.differences(b)
        self.blocks[bid] = b

    def differences(self, b):
        """what an instance of v1 starts with, or can choose, that the first one doesn't (OSC B starts switched off)"""
        def what(v):
            return {k: num(self.P[v][k]) if k != 'choices' else self.P[v][k] for k in ('min', 'max', 'def', 'choices') if k in self.P[v]}

        v1, out = b['v1'], {}
        insts = v1['instances']
        for i, tpl in v1['paramMap'].items():
            here = [x for x in insts if tpl.format(**insts[x]) in self.P]
            base = what(tpl.format(**insts[here[0]]))
            for x in here[1:]:
                d = {k: v for k, v in what(tpl.format(**insts[x])).items() if v != base.get(k)}
                if d:
                    out.setdefault(x, {})[i] = d
        if out:
            v1['byInstance'] = out
        for part in b.get('parts', []):
            for i, tpl in v1['partMap'][part['id']].items():
                base = None
                for x in insts:
                    for n in range(1, part['count'] + 1):
                        v = tpl.format(**insts[x], n=n)
                        if v not in self.P:
                            continue
                        base = base or what(v)
                        d = {k: y for k, y in what(v).items() if y != base.get(k)}
                        if d:
                            v1.setdefault('partByInstance', {}).setdefault(part['id'], {}).setdefault(f'{x}.{n}', {})[i] = d

    def cost(self, types, apps, variant=None):  # of the variant that costs most, so that a budget never says too little
        rows = [r for r in self.cost_rows if r['type'] in types and r['osc_pct_per_voice_median'] and (not variant or r['variant'] == variant)]
        for app in apps:
            here = [r for r in rows if APP_OF[r['app']] == app]
            if not here:
                continue
            by = collections.defaultdict(dict)
            for r in here:
                by[r['variant']]['unison' + r['unison'] if r['unison'].isdigit() else 'voice'] = num(round(float(r['osc_pct_per_voice_median']), 3))
            name, c = max(by.items(), key=lambda kv: max(kv[1].values()))
            c = dict(c)
            if len(by) > 1:
                c['variant'] = name
            c['unit'] = '% of an M2 core per voice'
            return c
        return None

    # an oscillator, a filter or an effect: what its synths' controls say
    OSC_SHARED = ['on', 'oct', 'semi', 'cents', 'level', 'pan', 'unison', 'detune', 'spread', 'phase', 'keytrk', 'blend', 'dcurve', 'dest',
                  'free', 'freenote', 'warp', 'warp_ratio', 'warp_depth', 'warp_fb', 'warp_mix']
    FILTER_SHARED = ['on', 'mode', 'cutoff', 'reso', 'drive', 'keytrk', 'env', 'vel']
    ID_OF = {'PULSE W': 'pw', 'PULSE W.': 'pw'}

    def local_ids(self, entry, shared, prefix):
        """{synth: {v1 suffix: local id}}, {local id: {what}}: one id for what is the same control in two synths"""
        maps, info = {}, collections.OrderedDict()
        for face in entry['faces']:
            labels = collections.OrderedDict()  # v1 suffix: [controls]
            for c in face['controls']:
                labels.setdefault(c['param'], []).append(c)
            m, taken = {}, set(x for x in shared if x in labels)
            for s, cs in labels.items():
                names = list(collections.OrderedDict.fromkeys(c['label'] for c in cs))
                bare = re.sub(prefix, '', s)
                if s in shared:
                    i = s
                elif len(names) > 1 or not names[0]:  # (called something else in each of its modes, or a menu without a name)
                    i = bare
                else:
                    i = self.ID_OF.get(names[0], slug(names[0]))
                if i in taken and s not in shared:
                    i = slug(cs[0].get('page', '')) + '_' + i if cs[0].get('page') else bare
                if i in taken and s not in shared:
                    i = bare
                assert s in shared or i not in taken, (entry['type'], s, i)
                taken.add(i)
                m[s] = i
                e = info.setdefault(i, {'suffix': s, 'names': names, 'cs': cs, 'apps': [], 'defaults': {}})
                e['apps'] += face['apps']
                if s in face.get('defaults', {}):
                    e['defaults'][face['apps'][0]] = face['defaults'][s]
            for a in face['apps']:
                maps[a] = m
        return maps, info

    def typed(self, fam, entry, number, first, template, shared, prefix, words):
        maps, info = self.local_ids(entry, shared, prefix)
        order = [i for i in info if i not in shared] + [s for s in shared if s in info]
        if 'on' in order:
            order.remove('on')
            order.insert(0, 'on')
        apps = [a for a in APPS if a in maps]
        params, pmap, per_app = [], collections.OrderedDict(), {}
        for i in order:
            e = info[i]
            src = self.P[first(e['suffix'])]
            label = e['names'][0]
            name = strip_name(src['name'], words) if i in shared or not label or len(e['names']) > 1 else spelled(label)
            p = param(src, i, name)
            ds = list(e['defaults'].values())
            if ds:
                p['def'] = ds[0]
            own = next((c['choices'] for c in e['cs'] if 'choices' in c), None)
            if own:
                own_choices(p, own)
            modes = list(collections.OrderedDict.fromkeys(c['mode'] for x in info.values() for c in x['cs'] if 'mode' in c))
            mine = list(collections.OrderedDict.fromkeys(c['mode'] for c in e['cs'] if 'mode' in c))
            if len(mine) < len(modes):
                p['modes'] = mine  # (no other mode of the type shows it)
            if len(e['names']) > 1:
                p['names'] = {c['mode']: spelled(c['label']) for c in e['cs'] if 'mode' in c}
            if e['cs'][0].get('page'):
                p['page'] = e['cs'][0]['page']
            if len(e['apps']) < len(apps):
                p['apps'] = [a for a in apps if a in e['apps']]
            params.append(p)
            pmap[i] = template(e['suffix'])
        for a in apps:
            d = {i: template(s) for s, i in maps[a].items() if template(s) != pmap[i]}
            if d:
                per_app[a] = d
        return apps, params, pmap, per_app

    # what is heard without being among the controls tools/blockviews finds (tools/layouts --hidden finds them): type:
    # (v1 suffix, id, name, whether a panel shows it). Granular's are there while WAVE is a live input, on B and C
    HEARD = {'Granular': [('p5', 'length', 'Live Length', True), ('p6', 'freeze', 'Freeze', True)],
             'Nebula': [('c2', 'age', 'Age', False)], 'Multisample': [('shape', 'shape', 'Shape', False)]}

    def oscillators(self):
        for n, e in self.C['osc'].items():
            key = self.T['oscTypes'][int(n)]
            group, name = key.split(':')
            dup = sum(k.split(':')[1] == name for k in self.T['oscTypes']) > 1
            bid = 'osc.' + slug(name if not dup else name + ' ' + group)
            apps, params, pmap, per_app = self.typed('osc', e, n, lambda s: 'oscA_' + s, lambda s: 'osc{slot}_' + s, self.OSC_SHARED,
                                                     r'^(contagion|outbreak|shape3d|shape|twb)_', ['Osc A Contagion', 'Osc A Outbreak', 'Osc A'])
            for suffix, i, label, shown in self.HEARD.get(name, []):
                q = param(self.P['oscA_' + suffix], i, label)
                if not shown:
                    q['shown'] = False
                params.append(q)
                pmap[i] = 'osc{slot}_' + suffix
            v1 = {'apps': apps, 'instances': {f'o{i + 1}': {'slot': s} for i, s in enumerate('ABCDEF')},
                  'select': {'param': 'osc{slot}_type', 'number': int(n), 'type': key}, 'paramMap': pmap}
            if per_app:
                v1['paramMapByApp'] = per_app
            self.add(bid, name, 'voice', ([('fm', 'audio-mod'), ('sync', 'trigger')], [('out', 'audio')]), params, v1, tags=[group],
                     cost=self.cost([name], apps), hidden=e.get('hidden'))

    def filters(self):
        for n, e in self.C['filter'].items():
            name = self.T['filterTypes'][int(n)]
            apps, params, pmap, per_app = self.typed('filter', e, n, lambda s: s if s.startswith('amaf_') else 'f1_' + s,
                                                     lambda s: s.replace('amaf_f1_', 'amaf_f{slot}_') if s.startswith('amaf_') else 'f{slot}_' + s,
                                                     self.FILTER_SHARED, r'^(amaf_f1|ax)_', ['Filter 1'])
            assert not per_app, name
            self.add('filter.' + slug(name), name, 'voice', ([('in', 'audio'), ('fm', 'audio-mod')], [('out', 'audio')]), params,
                     {'apps': apps, 'instances': {'f1': {'slot': '1'}, 'f2': {'slot': '2'}}, 'select': {'param': 'f{slot}_type', 'number': int(n), 'type': name},
                      'paramMap': pmap}, hidden=e.get('hidden'))

    # effects whose licence isn't the engine's own (THIRD_PARTY.md)
    FX_LICENCE = {'Step Gate': 'MIT', 'Grain Cloud': 'MIT', 'Pan Flow': 'MIT', 'Limiter': 'MIT', 'Wavefolder': 'MIT', 'Dub Chamber': 'AGPL-3.0-or-later',
                  'Band Tamer': 'AGPL-3.0-or-later', 'Impulse Room': 'AGPL-3.0-or-later', 'Artifactor': 'AGPL-3.0-or-later'}

    def effects(self):
        inst = collections.OrderedDict((f'fx{n}', {'node': f'fx{n}'}) for n in range(1, 11))
        inst.update((f'l{l}fx{s}', {'node': f'lane{l}fx{s}'}) for l in range(1, 5) for s in range(1, 6))
        for n, e in self.C['fx'].items():
            f, name = e['faces'][0], self.T['fxKinds'][int(n)]
            for g in e['faces'][1:]:
                assert g['knobs'] == f['knobs'] and len(g.get('settings', [])) == len(f.get('settings', [])), name
            params = [param(self.P['fx1_on'], 'on', 'On'), param(self.P['fx1_mix'], 'mix', 'Mix')]
            params[1]['def'] = num(f['mix'])
            pmap = collections.OrderedDict([('on', '{node}_on'), ('mix', '{node}_mix')])
            for k, knob in enumerate(f['knobs']):
                i = slug(knob['label'])
                if not i:
                    continue
                if i in pmap:
                    i += '_' + str(k + 1)
                p = param(self.P[f'fx1_p{k + 1}'], i, knob['label'])
                p['def'] = num(knob['def'])
                params.append(p)
                pmap[i] = '{node}_p' + str(k + 1)
            settings = []
            for at, s in enumerate(f.get('settings', [])):  # (kept in the patch beside the effect, not as parameters)
                q = {k: (num(v) if isinstance(v, float) else v) for k, v in s.items() if v != '' and not (k == 'knob' and v == -1) and not (k == 'skew' and v == 1)}
                if 'knob' in q:
                    q['knob'] = pmap_id(pmap, q['knob']) if q['knob'] < 8 else 'mix'
                for g in e['faces'][1:]:  # (Orbital has fewer MSEGs to choose from)
                    d = {k: num(v) if isinstance(v, float) else v for k, v in g['settings'][at].items() if v != s.get(k)}
                    if d:
                        q.setdefault('byApp', {}).update({a: d for a in g['apps']})
                settings.append(q)
            self.add('fx.' + slug(name), name, 'global', ([('in', 'audio')], [('out', 'audio')]), params,
                     {'apps': [a for a in APPS if any(a in g['apps'] for g in e['faces'])], 'instances': inst, 'select': {'param': '{node}_type', 'number': int(n), 'type': name},
                      'paramMap': pmap}, settings=settings, licence=self.FX_LICENCE.get(name, 'MPL-2.0'), hidden=e.get('hidden'))

    # everything else: whatever of the parameter table starts as it says, {..} filled in from each instance
    def plain(self, bid, name, scope, ports, instances, prefixes=(), ids=(), parts=(), words=(), names=None, **more):
        def grow(inst, prefixes, ids):
            got = collections.OrderedDict()  # local id: (v1 template, v1 id)
            for tpl, mine in prefixes:
                pre = tpl.format(**inst)
                for v in self.P:
                    if v.startswith(pre):
                        got[mine + re.sub(r'([AB])$', lambda m: '_' + m[1].lower(), v[len(pre):])] = (tpl + v[len(pre):], v)
            for x in ids:
                tpl, i = x if isinstance(x, tuple) else (x, x)
                if tpl.format(**inst) in self.P:
                    got[i] = (tpl, tpl.format(**inst))
            return got

        def collect(prefixes, ids, extra):
            params, pmap, only = collections.OrderedDict(), collections.OrderedDict(), {}
            for iid, inst in ((k, {**i, **x}) for k, i in instances.items() for x in extra):
                for i, (tpl, v) in grow(inst, prefixes, ids).items():
                    assert pmap.setdefault(i, tpl) == tpl, (bid, i)
                    only.setdefault(i, []).append(iid)
                    if i in params and num(self.P[v]['max']) > params[i]['max'] and 'choices' in params[i]:  # (OSC D's X-Mod can take A, B or C; OSC B's only A)
                        params[i].update(max=num(self.P[v]['max']), choices=self.P[v]['choices'])
                    if i not in params:
                        n = strip_name(self.P[v]['name'], words)
                        params[i] = param(self.P[v], i, names(n) if callable(names) else (names or {}).get(i, n))
                        if len(self.apps_of(v)) < len(apps):
                            params[i]['apps'] = list(self.apps_of(v))
                        if 'overrides' in self.P[v]:
                            params[i]['byApp'] = {a: {k: num(x) if isinstance(x, (int, float)) else x for k, x in o.items()} for a, o in self.P[v]['overrides'].items()}
            return params, pmap, {i: x for i, x in only.items() if len(x) < len(instances)}

        first = [v for inst in instances.values() for _, v in grow(inst, prefixes, ids).values()]
        apps = [a for a in APPS if any(a in self.apps_of(v) for v in first)]
        params, pmap, only = collect(prefixes, ids, [{}])
        assert params, bid
        v1 = {'apps': apps, 'instances': instances, 'paramMap': pmap}
        if only:
            v1['only'] = only
        made = []
        for pt in parts:
            q, m, _ = collect(pt['prefixes'], (), [{'n': n} for n in range(1, pt['count'] + 1)])
            made.append({'id': pt['id'], 'name': pt['name'], 'count': pt['count'], 'params': [{**p, 'name': re.sub('^' + pt['word'] + r' ?\d+ ', '', p['name'])} for p in q.values()]})
            v1.setdefault('partMap', {})[pt['id']] = m
            count = {i: [n for n in range(1, pt['count'] + 1) if m[i].format(**next(iter(instances.values())), n=n) in self.P] for i in m}
            o = {i: ns for i, ns in count.items() if len(ns) < pt['count']}  # (line 1 has no EXT PHASE)
            if o:
                v1.setdefault('partOnly', {})[pt['id']] = o
        self.add(bid, name, scope, ports, list(params.values()), v1, parts=made, **more)

    def rest(self):
        audio_in, audio, ctl = ('in', 'audio'), ('out', 'audio'), ('out', 'control')
        one = lambda i: {i: {}}
        many = lambda i, n: {f'{i}{k}': {'n': k} for k in range(1, n + 1)}
        plain = self.plain
        plain('filter.morph', 'Morph Filter', 'voice', ([audio_in, ('fm', 'audio-mod')], [audio]), {'m1': {'p': 'mf', 'm': 1}, 'm2': {'p': 'mf2', 'm': 2}},
              [('{p}_', ''), ('{p}A_', 'a_'), ('{p}B_', 'b_'), ('amaf_m{m}a_', 'a_dual_'), ('amaf_m{m}b_', 'b_dual_')], words=['Morph Filter', 'Morph'], tags=['two filters'])
        plain('source.sub', 'Sub', 'voice', ([], [audio]), one('sub'), [('sub_', '')], words=['Sub'])
        plain('source.noise', 'Noise', 'voice', ([], [audio]), one('noise'), [('noise_', '')], words=['Noise'])
        plain('source.ring', 'Ring', 'voice', ([('a', 'audio-mod'), ('b', 'audio-mod')], [audio]), one('ring'), [('ring_', '')], words=['Ring'])
        plain('source.hold', 'Sample and Hold', 'voice', ([('in', 'audio-mod')], [ctl]), one('hold'), [('hold_', '')])
        op = lambda p, w, n: [{'id': 'op', 'name': 'Operator', 'count': n, 'prefixes': [(p + 'op{n}_', '')], 'word': w}]
        plain('engine.fm', 'FM Engine', 'voice', ([], [audio]), one('fm'), [('fm_', '')], parts=op('fm', '(?:FM )?Op', 11), words=['FM'], cost=self.cost(['FM engine'], ['orbital'], 'Hybrid'), licence='MPL-2.0 AND Apache-2.0')
        plain('engine.dx7', 'IFM Engine', 'voice', ([], [audio]), one('dx7'), [('dx7_', '')], parts=op('dx7', '(?:IFM )?Op', 6), words=['IFM'], cost=self.cost(['FM engine'], ['orbital'], 'DX7'), licence='MPL-2.0 AND Apache-2.0')
        plain('engine.fmx', 'IFM-X Engine', 'voice', ([], [audio]), one('fmx'), [('fmx_', '')], parts=op('fmx', '(?:IFM-X )?Op', 8), words=['IFM-X'], cost=self.cost(['FM engine'], ['orbital'], 'FM-X'), licence='MPL-2.0 AND Apache-2.0')
        plain('engine.pd', 'PD Engine', 'voice', ([], [audio]), {'pd1': {'b': ''}, 'pd2': {'b': 'b'}}, [('pd{b}_', ''), ('pd{b}p_', 'pitch_')], words=['PD 2', 'PD'],
              parts=[{'id': 'mod', 'name': 'Module', 'count': 8, 'prefixes': [('pd{b}{n}_', '')], 'word': '(?:PD )?M'}, {'id': 'line', 'name': 'Line', 'count': 4, 'prefixes': [('pd{b}l{n}_', '')], 'word': '(?:PD )?Line'}],
              cost=self.cost(['PD (Engine A)'], ['equinox']))
        plain('engine.dco', 'DCO Engine', 'voice', ([], [audio]), one('dco'), [('dco_', ''), ('dco1_', 'dco1_'), ('dco2_', 'dco2_')], words=['DCO'], cost=self.cost(['DCO (Engine B)'], ['equinox']))
        plain('mixer.pd_pair', 'PD 1 and PD 2', 'voice', ([('a', 'audio'), ('b', 'audio')], [audio]), one('pdpair'), [('pdd_', '')], names={'ring': 'PD 1 x PD 2 Ring'})
        plain('mixer.pair', 'Pair', 'voice', ([('a', 'audio'), ('b', 'audio')], [('out', 'audio')]), {'j1': {'n': '1'}, 'j2': {'n': '2'}, 'j3': {'n': '3'}}, [('pair{n}_', '')], names=lambda n: re.sub(r'^Pair \S+ ', '', n))
        plain('util.key_zone', 'Key Zone', 'voice', ([audio_in], [audio]), {f'z{i + 1}': {'slot': s} for i, s in enumerate(['A', 'B', 'C', 'D', 'E', 'F', 'Sub', 'Noise', 'Ring', 'PD', 'DCO', 'FM', 'DX7', 'FMX'])}, [('osc{slot}_key_', '')], names=lambda n: re.sub(r'^.*?(?=(Lowest|Highest|Fade))', '', n))
        plain('mixer.osc_scan', 'Oscillator Scan', 'voice', ([audio_in], [audio]), one('scan'), [('osc_scan_', '')], names=lambda n: re.sub(r'^Oscillator Scan ?', '', n) or 'On')
        plain('mixer.xmod', 'X-Mod', 'voice', ([('carrier', 'audio-mod'), ('modulator', 'audio-mod')], [('out', 'audio-mod')]), {'xb': {'slot': 'b'}, 'xc': {'slot': 'c'}, 'xd': {'slot': 'd'}, 'xe': {'slot': 'e'}, 'xf': {'slot': 'f'}}, [('xm{slot}_', '')], words=['X-Mod B', 'Osc B'])
        plain('mixer.pins', 'Pin Matrix', 'voice', ([('a', 'audio-mod'), ('b', 'audio-mod'), ('c', 'audio-mod'), ('noise', 'audio-mod'), ('ring', 'audio-mod'), ('hold', 'audio-mod')], [('out', 'audio-mod')]),
              {f'p{i + 1}': {'slot': s} for i, s in enumerate('ABCDEF')}, [('pin{slot}_', '')], names=lambda n: re.sub(r'^Pin (.*) > A ', r'\1 > ', n))
        plain('mixer.engines', 'Engine Mix', 'voice', ([('a', 'audio'), ('b', 'audio')], [audio]), one('mix'), ids=[('mix_a', 'a'), ('mix_b', 'b')])
        plain('mixer.filter_routing', 'Filter Routing', 'voice', ([audio_in], [audio]), one('route'), ids=[('filter_routing', 'routing')])
        plain('shaper.pre_drive', 'Drive', 'voice', ([audio_in], [audio]), one('drive'), ids=[('pre_drive', 'drive')])
        plain('shaper.vca', 'VCA', 'voice', ([audio_in, ('level', 'control')], [audio]), one('vca'), ids=[('vca_char', 'character')])
        plain('util.feedback', 'Feedback', 'voice', ([audio_in], [audio]), one('fb'), ids=[('feedback', 'amount')])
        plain('util.voice', 'Voices', 'global', ([], []), one('voice'), ids=['poly_mode', 'voices', 'glide', 'glide_mode', 'glide_legato', 'drift', 'stack', 'stack_detune', 'stack_spread'])
        plain('util.tuning', 'Tuning', 'global', ([], []), one('tuning'), ids=['scale', 'scale_key', 'tuning', 'tuning_root', ('tune_a4', 'a4')])
        plain('util.split', 'Split', 'global', ([], []), one('split'), [('split_', '')], words=['Split'])
        plain('util.mpe', 'MPE', 'global', ([], []), one('mpe'), [('mpe_', '')], words=['MPE'])
        plain('util.output', 'Output', 'global', ([audio_in], [audio]), one('out'), ids=['master', 'limiter'])
        plain('util.arp', 'Arpeggiator', 'global', ([('in', 'trigger')], [('out', 'trigger')]), one('arp'), [('arp_', '')], words=['Arp'])
        plain('util.morph', 'Patch Morph', 'global', ([('by', 'control')], []), one('morph'), [('morph_', '')], words=['Morph'])
        plain('util.fx_rack', 'Effects Rack', 'global', ([audio_in], [audio]), one('rack'), [('prob_', '')], ids=[('fx_mode', 'mode')], words=['Prob', 'FX'],
              parts=[{'id': 'lane', 'name': 'Lane', 'count': 4, 'prefixes': [('lane{n}_', '')], 'word': 'Lane'}])
        plain('mod.env', 'Envelope', 'voice', ([('gate', 'trigger')], [ctl]), {'amp': {'p': 'ampenv'}, 'filter': {'p': 'filtenv'}}, [('{p}_', '')], words=['Amp Env', 'Filter Env'])
        plain('mod.lfo', 'LFO', 'voice', ([('reset', 'trigger')], [ctl]), many('lfo', 12), [('lfo{n}_', '')], words=['LFO 1'])
        plain('mod.mseg', 'MSEG', 'voice', ([('reset', 'trigger')], [ctl]), many('mseg', 12), [('mseg{n}_', '')], words=['MSEG 1'])
        plain('mod.random', 'Random', 'voice', ([('reset', 'trigger')], [ctl]), many('rand', 6), [('rand{n}_', '')], words=['Rand 1', 'Random 1'])
        plain('mod.xy', 'XY Pad', 'global', ([], [('x', 'control'), ('y', 'control')]), many('xy', 2), [('xy{n}_', '')], words=['XY 1'])
        plain('mod.keys', 'Keyboard', 'voice', ([], [ctl]), one('keys'), [('src_', '')], ids=['bend'])
        plain('mod.macro', 'Macro', 'global', ([], [ctl]), many('macro', 8), ids=[('macro{n}', 'value')], names={'value': 'Value'})

    def make(self, folder):
        self.oscillators(), self.filters(), self.effects(), self.rest()
        for bid, b in self.blocks.items():
            fam, name = bid.split('.', 1)
            p = pathlib.Path(folder) / fam / (name + '.json')
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text(b))
        return self.blocks


def pmap_id(pmap, k):
    return next(i for i, v in pmap.items() if v == '{node}_p' + str(k + 1))


def text(v, depth=0):  # a line each for a parameter, a port, a mapping: a change shows as the lines it is
    one = json.dumps(v, ensure_ascii=False)
    if depth and (len(one) + depth < 150 or depth >= 2 and isinstance(v, dict) and 'id' in v and 'params' not in v):
        return one
    pad, end = ' ' * (depth + 1), ' ' * depth
    if isinstance(v, dict):
        s = '{\n' + ',\n'.join(f'{pad}{json.dumps(k)}: {text(x, depth + 1)}' for k, x in v.items()) + '\n' + end + '}'
    elif isinstance(v, list) and any(isinstance(x, (dict, list)) for x in v):
        s = '[\n' + ',\n'.join(pad + text(x, depth + 1 if depth else 2) for x in v) + '\n' + end + ']'
    else:
        s = one
    return s if depth else s + '\n'


# ---- faces: a panel's pages, and what is where on them ---------------------------------------------------------------------
# the panels that aren't a type's: the face's name (the block most of it is of; a face can show other blocks' settings too)
PANELS = {'source.sub': 'source.sub', 'source.noise': 'source.noise', 'source.ring': 'source.ring', 'source.hold': 'source.hold', 'hold': 'source.hold_noise',
          'mixer.xmodb': 'mixer.xmod_b', 'mixer.xmodc': 'mixer.xmod', 'mixer.voice': 'mixer.voice', 'mixer.pair1': 'mixer.pair', 'mixer.pair2': 'mixer.pair_cd', 'mixer.levels': 'mixer.engines', 'mixer.pins': 'mixer.pins',
          'filter.route': 'mixer.filter_routing', 'env.amp': 'mod.env_amp', 'env.filter': 'mod.env', 'lfo.1': 'mod.lfo', 'mseg.1': 'mod.mseg', 'rand.1': 'mod.random', 'xy.1': 'mod.xy', 'keys': 'mod.keys',
          'engine.fm': 'engine.fm', 'engine.dx7': 'engine.dx7', 'engine.fm8': 'engine.fmx', 'engine.pd': 'engine.pd', 'engine.pddual': 'mixer.pd_pair',
          'mod.pdenv': 'engine.pd_envelopes', 'engine.dco': 'engine.dco'}
FACE_BLOCK = {'source.hold_noise': 'source.hold', 'mixer.xmod_b': 'mixer.xmod', 'mixer.pair_cd': 'mixer.pair', 'mod.env_amp': 'mod.env', 'mixer.voice': 'util.feedback', 'engine.pd_envelopes': 'engine.pd'}
AREA = [292, 226]
# the parts a panel draws itself, which a layout file only places
DRAWN = {('osc.digital', 'MORE'): 'steps', ('osc.wave_scan', 'MORE'): 'scan_set', ('osc.y_csx', 'LAYERS'): 'layers', ('osc.y_sy', 'OPS'): 'operators', ('mod.xy', 'MOVES'): 'moves'}


def owners(blocks):
    """{synth: {v1 parameter: [(block, instance, its id there)]}}; a part's: 'op1.level'"""
    out = {a: collections.defaultdict(list) for a in APPS}
    for bid, b in blocks.items():
        v1 = b['v1']
        for a in v1['apps']:
            m = {**v1['paramMap'], **v1.get('paramMapByApp', {}).get(a, {})}
            for iid, inst in v1['instances'].items():
                for i, tpl in m.items():
                    if not (a in v1.get('paramMapByApp', {}) and next((p.get('apps', [a]) for p in b['params'] if p['id'] == i), [a]).count(a) == 0):
                        out[a][tpl.format(**inst)].append((bid, iid, i))
                for pt in b.get('parts', []):
                    for i, tpl in v1['partMap'][pt['id']].items():
                        for n in range(1, pt['count'] + 1):
                            out[a][tpl.format(**inst, n=n)].append((bid, iid, f"{pt['id']}{n}.{i}"))
                if 'select' in v1:
                    out[a][v1['select']['param'].format(**inst)].append((bid, iid, '@type'))
    return out


def faces(args):
    blocks = {b['id']: b for b in (load(f) for f in sorted((ROOT / 'blocks').glob('*/*.json')))}
    own = owners(blocks)
    tables = load(ROOT / 'apps/framework.json')['tables']
    made = collections.OrderedDict()  # face: [{apps, pages, variants}]
    for a in args:
        app, path = a.split('=', 1)
        for b in load(path):
            for t in b['types']:
                if b['id'] in TYPED:
                    fam = TYPED[b['id']][0]
                    sel = [i for i, x in blocks.items() if x['family'] == fam and x['v1'].get('select', {}).get('number') == t['number']]
                    name = tables[{'osc': 'oscTypes', 'filter': 'filterTypes', 'fx': 'fxKinds'}[fam]]['items'][t['number']].split(':')[-1]
                    if name != t['type']:
                        continue
                    face = block = sel[0]
                elif b['id'] == 'filter.morph2' or b['id'] == 'filter.morph1' and app == 'equinox':  # (Equinox's first one has FILTER FM)
                    face, block = 'filter.morph' + ('_fm' if b['id'] == 'filter.morph1' else ''), 'filter.morph'
                    if t is not b['types'][0]:  # (its types are variants: each side has its own)
                        continue
                elif b['id'] in PANELS:
                    if t is not b['types'][0]:  # (the FM engine's three: one face, and its variants)
                        continue
                    face = PANELS[b['id']]
                    block = FACE_BLOCK.get(face, face)
                else:
                    continue
                kinds = {}
                for c in t['controls'] + [c for x in b['types'] for c in x['controls']]:
                    kinds.setdefault(c['param'], c)

                def where(v):  # its name in this block, or in another
                    cand = own[app].get(v, [])
                    mine = [c for c in cand if c[0] == block]
                    if not mine and not cand:
                        raise SystemExit(f'{face}: {v}: no block has it')
                    bid, iid, i = (mine or cand)[0]
                    first = {'mixer.xmodc': 'xc', 'mixer.pair2': 'j2', 'filter.morph2': 'm2', 'env.filter': 'filter'}.get(b['id']) or next(iter(blocks[bid]['v1']['instances']))  # (the one this panel is of)
                    return i if bid == block and iid == first else f'{bid}/{iid}/{i}'

                def pages_of(layout, controls):
                    out = []
                    for pg in layout:
                        rows, head = collections.defaultdict(list), []
                        for it in pg['items']:
                            x, y, w, h = it['at']
                            if 'param' in it:
                                c = next((c for c in controls if c['param'] == it['param'] and c.get('page') == (pg['page'] or None)), kinds.get(it['param'], {}))
                                q = {'id': where(it['param']) if 'also' not in it or any(o[0] == block for o in own[app].get(it['param'], [])) else '', 'kind': c.get('kind', 'control')}
                                if q['id'].endswith('@type'):  # (the menu that says which type it is: not a setting of the type)
                                    q = {'is': 'type'}
                                if 'also' in it:  # (MODE: what the type has there, its mode or its slope or nothing)
                                    q['kind'] = 'mode'
                                    c = {}
                                    here = {p['id'] for p in blocks[block]['params']}
                                    if q['id'] not in here and block != 'filter.morph':
                                        q = {'id': 'slope', 'kind': 'mode'} if 'slope' in here else {'is': 'empty'}
                                    elif any(o[0] == block for o in own[app].get(it['also'], [])):
                                        q['also'] = [where(it['also'])]
                                if c.get('label'):
                                    q['label'] = c['label']
                            else:
                                q = {'is': DRAWN.get((face, pg['page']), 'drawn') if it['is'] == 'drawn' else it['is']}
                                if it.get('text'):
                                    q['text'] = it['text']
                            if pg['page'] == 'ALL SETTINGS' and it['is' if 'is' in it else 'param'] == 'drawn':
                                if w < 20:
                                    continue  # (the list's scroll bar)
                                q, x, y, w, h = {'is': 'settings'}, 2, y, AREA[0] - 4, AREA[1] - y
                            if y < 0:
                                head.append((x, q))
                            else:
                                rows[(y, h)].append((x, w, q))
                        qs = [q for r in rows.values() for _, _, q in r]
                        pair = 'engine.pd/pd1/' if block == 'mixer.pd_pair' else ''
                        for pt in blocks['engine.pd' if pair else block].get('parts', []):  # (only the first one's settings: the page shows the one that is picked, 'op.level')
                            mine = [q for q in qs if re.match(pair + pt['id'] + r'\d+\.', q.get('id', ''))]
                            if mine and all(q['id'].startswith(pair + pt['id'] + '1.') for q in mine):
                                for q in mine:
                                    q['id'] = pair + pt['id'] + q['id'][len(pair + pt['id']) + 1:]
                        e = collections.OrderedDict(name=pg['page']) if pg['page'] else collections.OrderedDict()
                        e['rows'] = [{'y': y, 'h': h, 'items': [{**q, 'x': x, 'w': w} for x, w, q in sorted(v, key=lambda z: z[0])]} for (y, h), v in sorted(rows.items())]
                        out.append((e, [q for _, q in sorted(head, key=lambda z: z[0])]))
                    return out

                base = pages_of(t['layout'], t['controls'])
                got = collections.OrderedDict(head=base[0][1], pages=[p for p, _ in base])
                variants = []
                for m in t['moves']:
                    other = [c for x in b['types'] for c in x['controls']]
                    diff = [p for p, _ in pages_of(m['layout'], [c for c in t['controls'] if c.get('mode') == m_name(t, m)] or t['controls'] + other) if p not in got['pages']]
                    if not diff:
                        continue
                    key = where(m['param'])
                    same = [v for v in variants if v['pages'] == diff and key in v['when']]
                    if same:
                        same[0]['when'][key].append(m['value'])
                    else:
                        variants.append({'when': {key: [m['value']]}, 'pages': diff})
                if variants:
                    got['variants'] = variants
                fs = made.setdefault(face, [block, []])[1]
                hit = [f for f in fs if {k: v for k, v in f.items() if k != 'apps'} == got]
                if hit:
                    hit[0]['apps'].append(app)
                else:
                    fs.append({'apps': [app], **got})
    for f in (ROOT / 'faces').glob('*/*.json'):
        f.unlink()
    for face, (block, fs) in made.items():
        fam, name = face.split('.', 1)
        p = ROOT / 'faces' / fam / (name + '.json')
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text(collections.OrderedDict(schema='isvf.face', version=1, id=face, block=block, face='editor', size=AREA, layouts=fs)))
    print(len(made), 'faces,', sum(len(f) > 1 for _, f in made.values()), 'of them not the same in every synth')


def face_table():
    """core/BlockFaces.inc: every face's pages, with the v1 parameters its items are"""
    blocks = {b['id']: b for b in (load(f) for f in sorted((ROOT / 'blocks').glob('*/*.json')))}
    items, pages, variants, layouts, faces_ = [], [], [], [], []
    cs = lambda x: json.dumps(x, ensure_ascii=False) if x else '""'

    def v1_of(block, i, apps):
        if not i:
            return ''
        if '/' in i:
            bid, iid, i = i.split('/')
            if iid == 'pd1' and block == 'mixer.pd_pair':
                return v1_of(bid, i, apps)  # (or PD 2's: {b})
            return v1_of(bid, i, apps).format(**blocks[bid]['v1']['instances'][iid], n=1)
        b = blocks[block]
        if '.' in i:
            part, i = i.split('.')
            name, n = re.fullmatch(r'(.*?)(\d*)', part).groups()
            t = b['v1']['partMap'][name][i]
            return t.replace('{n}', n) if n else t
        return {**b['v1']['paramMap'], **b['v1'].get('paramMapByApp', {}).get(apps[0], {})}[i]

    def put(block, apps, ps):
        at = len(pages)
        for p in ps:
            first = len(items)
            for r in p['rows']:
                for q in r['items']:
                    items.append(f'{{{q["x"]}, {r["y"]}, {q["w"]}, {r["h"]}, {cs(v1_of(block, q.get("id"), apps))}, {cs(q.get("is", "") + (":" + q["text"] if q.get("text") else ""))}}}')
            pages.append(f'{{{cs(p.get("name"))}, {first}, {len(items) - first}}}')
        return at, len(pages) - at

    for f in sorted((ROOT / 'faces').glob('*/*.json')):
        d = load(f)
        sel = blocks[d['block']]['v1'].get('select', {}).get('number', -1)
        at = len(layouts)
        split = []  # (a layout whose knobs are other parameters in another synth, once for each)
        for l in d['layouts']:
            by = collections.OrderedDict()
            for a in l['apps']:
                by.setdefault(json.dumps(blocks[d['block']]['v1'].get('paramMapByApp', {}).get(a)), []).append(a)
            split += [{**l, 'apps': a} for a in by.values()]
        # LiveWire takes the layout with the most in it: it has the controls every synth brought (Orbital-ONE's when they tie)
        size = lambda l: sum(len(r['items']) for pg in l['pages'] + [q for v in l.get('variants', []) for q in v['pages']] for r in pg['rows'])
        # (an oscillator: as Orbital-ONE has it, or as the synth that brought it; its screen is drawn as theirs)
        old = next((l for l in split if 'orbital' in l['apps']), split[0] if split else None)
        lw = old if d['block'].startswith('osc.') else max(split, key=lambda l: (size(l), 'orbital' in l['apps'], -split.index(l))) if split else None
        for l in split:
            v0 = len(variants)
            base = put(d['block'], l['apps'], l['pages'])
            for v in l.get('variants', []):
                (k, vals), = v['when'].items()
                a, n = put(d['block'], l['apps'], v['pages'])
                variants.append(f'{{{cs(v1_of(d["block"], k, l["apps"]))}, {sum(1 << x for x in vals)}u, {a}, {n}}}')
            lw_here = here(blocks[d['block']]) or any('orbital' in x['apps'] for x in d['layouts']) or lw_params(blocks[d['block']])
            bits = sum(1 << APPS.index(a) for a in l['apps']) | (LIVEWIRE if lw_here and l is lw else 0)
            layouts.append(f'{{{bits}, {base[0]}, {base[1]}, {v0}, {len(variants) - v0}}}')
        faces_.append(f'{{{cs(d["id"])}, {cs(d["block"].split(".")[0])}, {sel}, {at}, {len(layouts) - at}}}')
    out = ['// Written by tools/blocks/blocks.py table, from faces/ and blocks/. Change those, not this.']
    for t, n, v in (('FaceItem', 'kFaceItems', items), ('FacePage', 'kFacePages', pages), ('FaceVariant', 'kFaceVariants', variants), ('FaceLayout', 'kFaceLayouts', layouts), ('Face', 'kFaces', faces_)):
        out += [f'static const {t} {n}[] = {{'] + ['    ' + x + ',' for x in v] + ['};']
    return '\n'.join(out) + '\n'


LIVEWIRE = 1 << len(APPS)  # (version 2's: not one of the five, it has blocks of several)
LW_OSC = ('centaur', 'oxide')
LW_ENGINES = ('engine.pd', 'engine.dco', 'mixer.pd_pair', 'mixer.engines')  # (Equinox-ONE's)


def lw_params(b):
    """LiveWire has a block's parameters, though not the block on its build page (the pins, S&H)"""
    if not hasattr(lw_params, 'ids'):
        lw_params.ids = set((ROOT / 'apps/params/livewire.txt').read_text().split())
    first = next(iter(b['v1'].get('instances', {}).values()), {})  # (the first instance's: pinA_...)
    try:
        ids = [v.format(**first) for v in b['v1'].get('paramMap', {}).values()]
    except (KeyError, IndexError):
        ids = []
    return bool(ids) and all(i in lw_params.ids for i in ids)


def only_here(b):
    """no v1 synth has it (its parameters are LiveWire's own)"""
    return not b['v1']['apps'] and lw_params(b)


def here(b):
    """LiveWire has the block"""
    return only_here(b) or 'orbital' in b['v1']['apps'] or b['id'] in LW_ENGINES or b['family'] == 'osc' and any(a in LW_OSC for a in b['v1']['apps'])


def layout_table():
    """core/Layout.inc: every block and where the v1 synths have one (its instances), each setting with its v1 parameter"""
    cs = lambda x: json.dumps(x, ensure_ascii=False)
    places, blocks, params = collections.OrderedDict(), [], []
    for f in sorted((ROOT / 'blocks').glob('*/*.json')):
        b = load(f)
        v1 = b['v1']
        kind = b['family'] if 'select' in v1 else b['id']  # (what can be in the same place)
        lw = here(b)  # (LiveWire has Orbital-ONE's blocks as they are there, and the other synths' oscillators)
        as_ = lw and ('' if only_here(b) else 'orbital' if 'orbital' in v1['apps'] else next(a for a in v1['apps'] if a in LW_OSC or b['id'] in LW_ENGINES))
        mask = lambda apps: (lambda l: sum(1 << APPS.index(a) for a in l) | (LIVEWIRE if as_ in l or lw and not as_ else 0))(list(apps))
        for iid, inst in v1['instances'].items():
            p = places.setdefault((kind, iid), [inst, v1.get('select', {}).get('param', ''), 0])
            p[2] |= mask(v1['apps'])
        first, ids = len(params), list(v1['instances'])
        only = lambda i: sum(1 << ids.index(x) for x in v1.get('only', {}).get(i, ids))
        for i, v in v1['paramMap'].items():
            others = [a for a, m in v1.get('paramMapByApp', {}).items() if i in m]
            if rest := mask(a for a in v1['apps'] if a not in others):
                params.append((i, v, rest, only(i)))
            params += [(i, v1['paramMapByApp'][a][i], mask([a]), only(i)) for a in others if a in v1['apps']]
        for part in b.get('parts', []):
            for i, v in v1['partMap'][part['id']].items():
                for n in v1.get('partOnly', {}).get(part['id'], {}).get(i, range(1, part['count'] + 1)):
                    params.append((f'{part["id"]}{n}.{i}', v.replace('{n}', str(n)), mask(v1['apps']), only(i)))
        blocks.append((b['id'], kind, v1.get('select', {}).get('number', -1), mask(v1['apps']), int(b['scope'] == 'global'), b['blockVersion'], first, len(params) - first, *cost_of(b)))
    out = ['// Written by tools/blocks/blocks.py table, from blocks/. Change those, not this.', 'static const BlockParam kBlockParams[] = {']
    out += [f'    {{{cs(i)}, {cs(v)}, {a}, 0x{o:x}u}},' for i, v, a, o in params] + ['};', 'static const BlockType kBlockTypes[] = {']
    out += [f'    {{{cs(i)}, {cs(k)}, {n}, {a}, {g}, {v}, {at}, {m}, {c:.3f}f, {u:.4f}f}},' for i, k, n, a, g, v, at, m, c, u in blocks] + ['};', 'static const Place kPlaces[] = {']
    nth = collections.Counter()
    for (kind, iid), (inst, sel, apps) in places.items():
        out.append(f'    {{{cs(iid)}, {cs(kind)}, {cs(sel.format(**inst) if sel else "")}, {cs(";".join(f"{k}={v}" for k, v in inst.items()))}, {apps}, {nth[kind]}}},')
        nth[kind] += 1
    return '\n'.join(out + ['};']) + '\n'


def cost_of(b):
    """one voice's cost, and each more unison voice's (from 1 to 8)"""
    c = b.get('cost', {})
    one = c.get('unison1', c.get('voice', 0))
    return one, max(0, (c['unison8'] - one) / 7) if 'unison8' in c else 0


CARDS = ('sub', 'noise', 'ring', 'morph1', 'morph2', 'filter1', 'filter2', 'route')


def engine_table():
    """core/EngineLayout.inc: the Engine page (layouts/engine.json)"""
    d = load(ROOT / 'layouts/engine.json')
    r = lambda c: f'{{{c["x"]}, {c["y"]}, {c["w"]}, {c["h"]}}}'
    out = ['// Written by tools/blocks/blocks.py table, from layouts/engine.json. Change that, not this.',
           f'constexpr int kEngCardHead = {d["cardHead"]}, kEngGap = {d["gap"]};']
    out += [f'constexpr int k{n.capitalize()}EditorW = {w}, k{n.capitalize()}EditorH = {h};' for n, (w, h) in d['editors'].items()]
    out += ['constexpr EngineRect kEngineCards[] = { // SUB to ROUTE'] + [f'    {r(d["cards"][c])}, // {c}' for c in CARDS] + ['};']
    most = max(map(int, d['oscillators']))
    out += [f'constexpr EngineRect kEngineOscCards[{most}][{most}] = {{ // with one oscillator, with two...']
    out += ['    {' + ', '.join(map(r, d['oscillators'][str(n)])) + '},' for n in range(1, most + 1)] + ['};']
    return '\n'.join(out) + '\n'


def engine_rust():
    """the same for the Rust screens"""
    d = load(ROOT / 'layouts/engine.json')
    r = lambda c: f'[{c["x"]}, {c["y"]}, {c["w"]}, {c["h"]}]'
    out = ['// Written by tools/blocks/blocks.py table, from layouts/engine.json. Change that, not this.', '// SPDX-License-Identifier: MPL-2.0',
           f'pub const kEngCardHead: i32 = {d["cardHead"]};', f'pub const kEngGap: i32 = {d["gap"]};']
    for n, (w, h) in d['editors'].items():
        out += [f'pub const k{n.capitalize()}EditorW: i32 = {w};', f'pub const k{n.capitalize()}EditorH: i32 = {h};']
    out += ['/// x, y, w, h: SUB to ROUTE', f'pub const ENGINE_CARDS: [[i32; 4]; {len(CARDS)}] = ['] + [f'    {r(d["cards"][c])}, // {c}' for c in CARDS] + ['];']
    out += ['/// with one oscillator, with two...', f'pub const ENGINE_OSC_CARDS: [&[[i32; 4]]; {len(d["oscillators"])}] = [']
    out += ['    &[' + ', '.join(map(r, d['oscillators'][str(n)])) + '],' for n in range(1, len(d['oscillators']) + 1)] + ['];']
    return '\n'.join(out) + '\n'


ENGINE_RUST = ROOT / 'rust/interstate-vst-ui/src/k/engine_layout.rs'


def check_engine(ok):
    d = load(ROOT / 'layouts/engine.json')
    ok(sorted(d['cards']) == sorted(CARDS), 'layouts/engine.json: not the cards the page has')
    for n, os in d['oscillators'].items():
        ok(len(os) == int(n), f'layouts/engine.json: {n} oscillators have {len(os)} cards')
        all_ = [(f'osc {i + 1} of {n}', c) for i, c in enumerate(os)] + list(d['cards'].items())
        for i, (name, c) in enumerate(all_):
            ok(c['x'] >= 0 and c['y'] >= 0 and c['x'] + c['w'] <= d['size'][0] and c['y'] + c['h'] <= d['size'][1], f'layouts/engine.json: {name} is off the page')
            for other, o in all_[:i]:
                ok(c['x'] >= o['x'] + o['w'] or o['x'] >= c['x'] + c['w'] or c['y'] >= o['y'] + o['h'] or o['y'] >= c['y'] + c['h'], f'layouts/engine.json: {name} is over {other}')


def m_name(t, m):  # the mode's name, as the controls say it
    c = next((c for c in t['controls'] if c['param'] == m['param']), {})
    modes = list(collections.OrderedDict.fromkeys(x['mode'] for x in t['controls'] if 'mode' in x))
    return modes[m['value']] if modes and m['value'] < len(modes) else None


def check_faces(blocks, ok):
    files = sorted((ROOT / 'faces').glob('*/*.json'))
    shown, have = collections.defaultdict(set), set()
    for f in files:
        d = load(f)
        w = str(f.relative_to(ROOT)) + ': '
        ok(d['schema'] == 'isvf.face' and d['id'] == f.parent.name + '.' + f.stem, w + 'not a face, or not in its place')
        ok(d['block'] in blocks, w + 'of no block')
        ok(d['size'] == AREA, w + 'not the size every panel has')
        have.add(d['block'])
        for l in d['layouts']:
            ids = lambda q: ([q['id']] if 'id' in q else []) + q.get('also', [])
            for pages in [l['pages']] + [v['pages'] for v in l.get('variants', [])]:
                for p in pages:
                    boxes = []
                    for r in p['rows']:
                        for q in r['items']:
                            box = (q['x'], r['y'], q['w'], r['h'])
                            x = w + p.get('name', '') + ' ' + q.get('id', q.get('is', '?'))
                            ok(box[0] >= 0 and box[1] >= 0 and box[0] + box[2] <= AREA[0] + 1 and box[1] + box[3] <= AREA[1], x + f' is outside: {box}')
                            for o in boxes:
                                ok(min(box[0] + box[2], o[0] + o[2]) - max(box[0], o[0]) <= 1 or min(box[1] + box[3], o[1] + o[3]) - max(box[1], o[1]) <= 1, x + ' overlaps something')
                            boxes.append(box)
            everything = l.get('head', []) + [q for pages in [l['pages']] + [v['pages'] for v in l.get('variants', [])] for p in pages for r in p['rows'] for q in r['items']]
            names = [i for q in everything for i in ids(q)] + [k for v in l.get('variants', []) for k in v['when']]
            for i in names:
                bid, _, mine = i.rpartition('/')
                b = blocks.get(bid.split('/')[0] if bid else d['block'])
                ok(b is not None, w + i + ': no such block')
                if not b:
                    continue
                part, _, pid = mine.rpartition('.')
                ps = b['params'] if not part else next((p['params'] for p in b.get('parts', []) if re.fullmatch(p['id'] + r'\d*', part)), [])
                ok(pid in [p['id'] for p in ps], w + i + ': no such setting')
                shown[b['id']].add((re.sub(r'\d+$', '', part), pid))
    # what no face reaches: the engine pages, and the global pages that aren't panels
    for bid, b in blocks.items():
        if b['id'] in have and b['family'] in ('osc', 'filter', 'fx'):
            for p in b['params']:
                ok(('', p['id']) in shown[bid] or p.get('shown') is False, f'{bid}: no face shows {p["id"]}')
        if b['family'] in ('osc', 'filter', 'fx'):
            ok(bid in have, f'{bid}: no face')
    return len(files), sorted(set(blocks) - have - {b for b in shown})


# ---- check -----------------------------------------------------------------------------------------------------------------
def expand(b, app=None):
    """every v1 parameter a block stands for, in one synth (None: in any): [(instance, v1 parameter)]"""
    v1, out = b['v1'], []
    for iid, inst in v1['instances'].items():
        maps = [v1['paramMap']] + ([{**v1['paramMap'], **m} for a, m in v1.get('paramMapByApp', {}).items() if app in (None, a)])
        got = {m[i].format(**inst) for m in maps for i in m if iid in v1.get('only', {}).get(i, [iid])}
        for part in b.get('parts', []):
            for i, tpl in v1['partMap'][part['id']].items():
                for n in v1.get('partOnly', {}).get(part['id'], {}).get(i, range(1, part['count'] + 1)):
                    got.add(tpl.format(**inst, n=n))
        if 'select' in v1:
            got.add(v1['select']['param'].format(**inst))
        out += [(iid, g) for g in sorted(got)]
    return out


def check():
    bad, checks = [], 0

    def ok(c, what):
        nonlocal checks
        checks += 1
        if not c:
            bad.append(what)

    P = collections.OrderedDict((p['id'], p) for p in load(ROOT / 'apps/framework.json')['params'])
    files = sorted((ROOT / 'blocks').glob('*/*.json'))
    blocks = {}
    for f in files:
        b = load(f)
        w = str(f.relative_to(ROOT)) + ': '
        ok(b.get('schema') == 'isvf.block' and b.get('version') == 1, w + 'not an isvf.block')
        ok(b['id'] == f.parent.name + '.' + f.stem and b['family'] == f.parent.name and b['family'] in FAMILIES, w + 'its id or family is not its place')
        ok(b['id'] not in blocks, w + 'its id is there twice')
        blocks[b['id']] = b
        for k in ('name', 'licence', 'credits', 'blockVersion'):
            ok(b.get(k), w + 'no ' + k)
        ok(b['scope'] in ('voice', 'global'), w + 'scope')
        ok(b['views'] == VIEWS, w + 'not its four views')
        for q in b['ports']['in'] + b['ports']['out']:
            ok(q['kind'] in KINDS, w + 'a port of no kind')
        for where, ps, m in [('', b['params'], b['v1']['paramMap'])] + [(p['id'] + '.', p['params'], b['v1']['partMap'][p['id']]) for p in b.get('parts', [])]:
            ids = [p['id'] for p in ps]
            ok(len(set(ids)) == len(ids), w + where + 'a parameter is there twice')
            ok(sorted(ids) == sorted(m), w + where + 'its parameters and its v1 map differ')
            for p in ps:
                x = w + where + p['id'] + ': '
                ok(re.fullmatch(r'[a-z0-9_]+', p['id']), x + 'not a plain id')
                ok(p['name'], x + 'no name')
                ok(p['min'] < p['max'] and p['min'] <= p['def'] <= p['max'], x + 'range or default')
                ok(p['type'] in ('float', 'int', 'bool', 'choice'), x + 'type')
                if p['type'] == 'choice' and 'choices' in p:
                    vals = p.get('values', list(range(int(p['min']), int(p['min']) + len(p['choices']))))
                    ok(len(vals) == len(p['choices']) and p['def'] in vals, x + 'choices')
                ok(p['type'] != 'choice' or 'choices' in p, x + 'a choice without choices')
    # every parameter of v1, exactly once: by one place (o1, f2, lfo3, ...); the types that can be in a place share it
    place, by = collections.defaultdict(set), collections.defaultdict(set)
    for bid, b in blocks.items():
        kind = b['family'] if 'select' in b['v1'] else bid
        for iid, v in expand(b):
            ok(v in P, f'{bid}: {v} is no parameter')
            place[v].add((kind, iid))
            by[v].add(bid)
    for v in P:
        if re.fullmatch(r'(filt|fx)\d+_ext\d+', v):  # (an outside block's settings, core/OutsideBlocks.h: its own block.json names them, no block here may)
            ok(not place[v], f'{v}: an outside block\'s setting, in {sorted(place[v])}')
            continue
        ok(len(place[v]) == 1, f'{v}: ' + (f'in {len(place[v])} places: {sorted(place[v])}' if place[v] else 'in no block'))
    for app in APPS:  # and each synth by itself: what it has, some block that it has stands for
        mine = {v for b in blocks.values() if app in b['v1']['apps'] for _, v in expand(b, app)}
        for v, p in P.items():
            if app in p.get('apps', APPS):
                ok(v in mine, f'{app}: {v}: in none of its blocks')
    fw = load(ROOT / 'apps/framework.json')['tables']
    for fam, table in (('osc', 'oscTypes'), ('filter', 'filterTypes'), ('fx', 'fxKinds')):
        nums = sorted(b['v1']['select']['number'] for b in blocks.values() if b['family'] == fam and 'select' in b['v1'])
        ok(nums == list(range(1 if fam == 'fx' else 0, len(fw[table]['items']))), f'{fam}: not a block for every type: {nums}')
    nfaces, faceless = check_faces(blocks, ok)
    check_engine(ok)
    ok(ENGINE_RUST.read_text() == engine_rust(), f'{ENGINE_RUST.name}: not what `blocks.py table` writes')
    ok((ROOT / 'core/EngineLayout.inc').read_text() == engine_table(), 'core/EngineLayout.inc: not what `blocks.py table` writes')
    ok((ROOT / 'core/BlockFaces.inc').read_text() == face_table(), 'core/BlockFaces.inc: not what `blocks.py table` writes')
    ok((ROOT / 'core/Layout.inc').read_text() == layout_table(), 'core/Layout.inc: not what `blocks.py table` writes')
    # and made again they are the same
    with tempfile.TemporaryDirectory() as t:
        Maker().make(t)
        made = {str(f.relative_to(t)): f.read_text() for f in pathlib.Path(t).glob('*/*.json')}
    have = {str(f.relative_to(ROOT / 'blocks')): f.read_text() for f in files}
    for f in sorted(set(made) | set(have)):
        ok(made.get(f) == have.get(f), f'blocks/{f}: not what `blocks.py make` writes')
    for x in bad[:60]:
        print('FAIL:', x)
    uncosted = sorted(i for i, b in blocks.items() if b['family'] in ('osc', 'engine') and 'cost' not in b)
    print(f'{len(blocks)} blocks, {len(P)} parameters; no cost measured yet: {", ".join(uncosted) or "none"}')
    print(f'{nfaces} faces; blocks that none of them shows: {", ".join(faceless)}')
    print(f'{checks - len(bad)} of {checks} checks passed')
    return 1 if bad else 0


def template(args):
    """blocks.py template params <block folder> <out folder>: block_params.inc and block_input.h for its checks
       blocks.py template check <block folder>: its manifest and faces (a block made from tools/block-template)"""
    cmd, folder = args[0], pathlib.Path(args[1])
    b = load(folder / 'block.json')
    if cmd == 'params':
        out = pathlib.Path(args[2]); out.mkdir(parents=True, exist_ok=True)
        types = {'float': 0, 'int': 1, 'bool': 2, 'choice': 3}
        rows = [f'{{"{p["id"]}", {float(p["min"])!r}f, {float(p["max"])!r}f, {float(p["def"])!r}f, {types[p["type"]]}}},' for p in b['params']]
        (out / 'block_params.inc').write_text('// written by blocks.py template params, from block.json\n' + '\n'.join(rows) + '\n')
        audio_in = any(q['kind'] in ('audio', 'audio-mod') for q in b['ports']['in'])
        (out / 'block_input.h').write_text(f'#pragma once\n#define ISVF_BLOCK_HAS_INPUT {"true" if audio_in else "false"}\n'
                                          f'#define ISVF_BLOCK_ID {json.dumps(b["id"])}\n#define ISVF_BLOCK_VERSION {int(b.get("blockVersion", 1))}\n'
                                          f'#define ISVF_BLOCK_FAMILY {json.dumps(b["family"])}\n')
        return 0
    bad, checks = [], 0

    def ok(c, what):
        nonlocal checks
        checks += 1
        if not c:
            bad.append(what)
    catalog = {load(f)['id'] for f in (ROOT / 'blocks').glob('*/*.json')}
    ok(b.get('schema') == 'isvf.block' and b.get('version') == 1, 'not an isvf.block')
    m = re.fullmatch(r'([a-z0-9_]+)\.([a-z]+)\.([a-z0-9_]+)', b.get('id', ''))
    ok(m and m.group(2) == b.get('family'), 'its id is not vendor.family.name with its own family')
    ok(b.get('family') in FAMILIES, 'family: one of ' + ', '.join(FAMILIES))
    ok(b.get('id') not in catalog, 'its id is a catalog block\'s already')
    ok(isinstance(b.get('blockVersion'), int) and b['blockVersion'] >= 1, 'blockVersion: a whole number from 1')
    for k in ('name', 'vendor', 'licence', 'credits'):
        ok(b.get(k), 'no ' + k)
    ok('GPL' not in b.get('licence', '').upper() or b.get('licenceApproved'), 'a GPL licence needs the catalog owner\'s yes (licenceApproved)')
    ok(b.get('scope') in ('voice', 'global'), 'scope: voice or global')
    ok(b.get('views') == VIEWS, 'views: ' + ', '.join(VIEWS))
    for q in b['ports']['in'] + b['ports']['out']:
        ok(q.get('kind') in KINDS, f'port {q.get("id")}: kind one of ' + ', '.join(KINDS))
    ids = [p['id'] for p in b['params']]
    ok(ids and len(set(ids)) == len(ids), 'a parameter is there twice, or none')
    for p in b['params']:
        x = p['id'] + ': '
        ok(re.fullmatch(r'[a-z0-9_]+', p['id']), x + 'not a plain id')
        ok(p.get('name'), x + 'no name')
        ok(p['min'] < p['max'] and p['min'] <= p['def'] <= p['max'], x + 'range or default')
        ok(p['type'] in ('float', 'int', 'bool', 'choice'), x + 'type')
        ok(p['type'] != 'choice' or len(p.get('choices', [])) == int(p['max'] - p['min']) + 1, x + 'one choice for each value')
    ok(set(b.get('faces', [])) >= {'card', 'editor'}, 'faces: a card and an editor at least')
    eng = load(ROOT / 'layouts/engine.json')
    sizes = {'card': [226, 160], 'editor': eng['editors'].get(b.get('family'), [300, 360])}
    for face in b.get('faces', []):
        f = folder / 'faces' / (face + '.json')
        ok(f.exists(), f'faces/{face}.json is missing')
        if not f.exists():
            continue
        d = load(f)
        w = f'faces/{face}.json: '
        ok(d.get('schema') == 'isvf.face' and d.get('block') == b['id'] and d.get('face') == face, w + 'not this block\'s ' + face)
        if face in sizes:
            ok(d.get('size') == sizes[face], w + f'size {sizes[face]}')
        W, H = d.get('size', [0, 0])
        shown = set()
        for lay in d.get('layouts', []):
            for page in lay.get('pages', []):
                for row in page.get('rows', []):
                    ok(row['y'] >= 0 and row['y'] + row['h'] <= H, w + f'a row at y {row["y"]} is outside')
                    last = -1
                    for it in sorted(row['items'], key=lambda i: i['x']):
                        ok(it['id'] in ids, w + f'{it["id"]} is no parameter')
                        ok(it['x'] >= last and it['x'] + it['w'] <= W, w + f'{it["id"]} overlaps or is outside')
                        last = it['x'] + it['w']
                        shown.add(it['id'])
        if face == 'editor':
            ok(shown == set(ids), w + 'leaves out ' + ', '.join(sorted(set(ids) - shown)))
    for x in bad:
        print('FAIL:', x)
    if 'cost' not in b:
        print('(no cost in the manifest yet: the block tests print it)')
    print(f'{b.get("id")}: {checks - len(bad)} of {checks} checks passed')
    return 1 if bad else 0


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    if cmd == 'controls' and len(sys.argv) > 2:
        controls(sys.argv[2:])
    elif cmd == 'faces' and len(sys.argv) > 2:
        faces(sys.argv[2:])
    elif cmd == 'table':
        (ROOT / 'core/BlockFaces.inc').write_text(face_table())
        (ROOT / 'core/EngineLayout.inc').write_text(engine_table())
        (ROOT / 'core/Layout.inc').write_text(layout_table())
        ENGINE_RUST.write_text(engine_rust())
    elif cmd == 'make':
        for f in (ROOT / 'blocks').glob('*/*.json'):
            f.unlink()
        print(len(Maker().make(ROOT / 'blocks')), 'blocks')
    elif cmd == 'check':
        sys.exit(check())
    elif cmd == 'template' and len(sys.argv) > 3:
        sys.exit(template(sys.argv[2:]))
    else:
        sys.exit(__doc__)
