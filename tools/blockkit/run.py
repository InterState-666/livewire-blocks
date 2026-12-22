#!/usr/bin/env python3
"""LiveWire's block builder, as it runs on the user's own GitHub (tools/blockkit/README.md). request.json, at the top of the
repository, says what is wanted:

  {"name": "tape_wow", "title": "Tape Wow", "family": "osc|filter|fx|mod", "vendor": "Jane Doe",
   "write": true, "wish": "what the musician asked for", "provider": "anthropic|openrouter|google", "model": "...", "rounds": 3}

  run.py source             the block's source, whole and checked, in out/source: written by the AI model (its key in
                            AI_KEY_<PROVIDER>) and sent back to it with the failed checks up to `rounds` times; or, with
                            "write": false, the user's own from my-blocks/<name>
  run.py build [arch]       this platform's part of the package, from out/source, in out/<name>.isvfblock (with checks; with an
                            arch, macOS only: for that one, unchecked)
  run.py pack <folders...>  the parts as one package, in out/block/<name>.isvfblock

Each writes out/report.json: {"ok", "message" (plain words), "attempts", "tokens"}. Only Python's own library, and for Claude the
`anthropic` package.
SPDX-License-Identifier: MPL-2.0"""
import json, os, pathlib, re, shutil, subprocess, sys, urllib.error, urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[2]
OUT = pathlib.Path(os.environ.get('BLOCK_OUT', 'out')).resolve()
FAMILIES = {'osc': 'an oscillator', 'filter': 'a filter', 'fx': 'an effect', 'mod': 'a modulator'}
EXAMPLES = {'osc': 'sine_fold', 'filter': 'two_pole', 'fx': 'ping_delay', 'mod': 'wobble'}
ALLOWED = set('algorithm array bit cmath complex cstddef cstdint cstring limits memory numbers numeric utility vector'.split())
BANNED = set('''system popen fopen freopen open openat creat socket connect fork vfork execve execv execvp execl execlp posix_spawn
 getenv setenv putenv unlink rmdir rename tmpfile mkstemp dlopen dlsym LoadLibraryA LoadLibraryW LoadLibraryExW GetProcAddress
 CreateProcessA CreateProcessW ShellExecuteA ShellExecuteW WinExec syscall mmap mprotect VirtualAlloc VirtualProtect abort exit
 _exit quick_exit atexit signal raise kill longjmp setjmp extern asm reinterpret_cast const_cast thread mutex ifstream ofstream
 fstream filesystem printf fprintf puts cout cerr import module'''.split())


class Stop(Exception):  # a reason in plain words, for the person: nothing more to try
    pass


def report(ok, message, **more):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'report.json').write_text(json.dumps({'ok': ok, 'message': message, **more}, indent=1) + '\n')
    print(message)


def request():
    r = json.loads((ROOT / 'request.json').read_text())
    if not re.fullmatch(r'[a-z][a-z0-9_]{0,39}', r.get('name', '')):
        raise Stop('The block needs a plain name: small letters, digits and _.')
    if r.get('family') not in FAMILIES:
        raise Stop('The block must be an oscillator, a filter, an effect or a modulator.')
    return r


# ---- the manifest and the two screens every block has

def plain(s, other):
    return re.sub(r'_+', '_', re.sub(r'[^a-z0-9]+', '_', str(s).lower())).strip('_') or other


def label(name):  # what fits under a knob
    w = str(name).upper()
    return w if len(w) <= 9 else ' '.join(x[:4] for x in w.split()[:2])[:9]


def face(b, which, W, H):
    menus = [p for p in b['params'] if p['type'] in ('choice', 'bool')]
    knobs = [p for p in b['params'] if p['type'] not in ('choice', 'bool')]
    rows = []

    def row(y, h, items, kind, across):
        w = (W - 4 * (across + 1)) // across
        rows.append({'y': y, 'h': h, 'items': [
            {'id': p['id'], 'kind': kind, **({'label': label(p['name'])} if kind == 'knob' else {}), 'x': 4 + i * (w + 4), 'w': w} for i, p in enumerate(items)]})
    if which == 'card':
        if menus:
            row(0, 20, menus[:2], 'menu', len(menus[:2]))
        if knobs:
            row(70, 62, knobs[:3], 'knob', len(knobs[:3]))
    else:
        for k in range(0, len(menus), 2):
            row(k // 2 * 22, 20, menus[k:k + 2], 'menu', len(menus[k:k + 2]) if len(menus) < 3 else 2)
        lines = [knobs[k:k + 4] for k in range(0, len(knobs), 4)] if len(knobs) > 6 else [knobs[k:k + 3] for k in range(0, len(knobs), 3)]
        for i, l in enumerate(lines):
            row(H - 66 * (len(lines) - i), 62, l, 'knob', 4 if len(knobs) > 6 else len(l))
    return {'schema': 'isvf.face', 'version': 1, 'id': b['id'], 'block': b['id'], 'face': which, 'size': [W, H],
            'layouts': [{'head': [], 'pages': [{'rows': rows}]}]}


def whole(m, r):
    """the manifest as the engine wants it, from what the model gave (its name, tags, parameters, credits)"""
    if not isinstance(m, dict) or not isinstance(m.get('params'), list):
        raise ValueError('the manifest needs "params", a list')
    if not 1 <= len(m['params']) <= 16:
        raise ValueError(f'a block has 1 to 16 parameters, and this has {len(m["params"])}')
    f = r['family']
    params = []
    for p in m['params']:
        t = p.get('type', 'float')
        q = {'id': plain(p.get('id', p.get('name', '')), 'p'), 'name': str(p.get('name', p.get('id', '')))[:24], 'min': p.get('min', 0),
             'max': p.get('max', 1), 'def': p.get('def', 0)}
        if t == 'bool':
            q.update(min=0, max=1)
        q['def'] = int(q['def']) if t in ('bool', 'choice', 'int') else q['def']
        if t == 'float':
            q['skew'] = p.get('skew', 1)
        q['type'] = t
        if t == 'choice':
            q['choices'] = [str(c)[:20] for c in p.get('choices', [])]
        params.append(q)
    audio = {'id': 'in', 'kind': 'audio', 'channels': 2}
    return {'schema': 'isvf.block', 'version': 1, 'id': f'{plain(r.get("vendor"), "user")}.{f}.{r["name"]}', 'blockVersion': 1,
            'name': str(r.get('title') or m.get('name') or r['name'])[:24], 'family': f, 'tags': [str(t) for t in m.get('tags', [])][:6],
            'scope': 'global' if f == 'fx' else 'voice', 'vendor': str(r.get('vendor') or 'User'),
            'ports': {'in': [{'id': 'fm', 'kind': 'audio-mod', 'channels': 1}] if f == 'osc' else [] if f == 'mod' else [audio],
                      'out': [{'id': 'out', 'kind': 'control' if f == 'mod' else 'audio', 'channels': 2}]},
            'params': params, 'faces': ['card', 'editor'], 'views': ['classic', 'popout', 'side', 'knobs'], 'picture': 'wave',
            'licence': 'MPL-2.0', 'credits': str(m.get('credits') or 'Made with LiveWire.')[:200]}


CMAKE = '''# {title}: a block for LiveWire (docs: the kit's README). SPDX-License-Identifier: MPL-2.0
cmake_minimum_required(VERSION 3.24)
project(isvf_block_{name} LANGUAGES CXX)
if(NOT CMAKE_BUILD_TYPE)
    set(CMAKE_BUILD_TYPE Release)
endif()
include(${{ISVF_FRAMEWORK}}/cmake/isvf_block.cmake)
isvf_add_block({name} SOURCES {sources})
'''


def finish(folder, r):
    """CMakeLists.txt, and the screens if it has none"""
    b = json.loads((folder / 'block.json').read_text())
    (folder / 'faces').mkdir(exist_ok=True)
    H = {'filter': 330}.get(b.get('family'), 360)
    for which, w, h in (('card', 226, 160), ('editor', 300, H)):
        f = folder / 'faces' / (which + '.json')
        if r.get('write') or not f.exists():
            f.write_text(json.dumps(face(b, which, w, h), indent=1) + '\n')
    src = ' '.join(sorted(p.name for p in folder.glob('*.cpp')))
    if not src:
        raise Stop('The block\'s folder has no .cpp file.')
    (folder / 'CMakeLists.txt').write_text(CMAKE.format(title=b.get('name', r['name']), name=r['name'], sources=src))


def lint(code):
    """a block only makes sound: code a model wrote is held to that before it is compiled or run anywhere"""
    bad = []
    if re.search(r'\\[ \t]*\r?\n', code) or '##' in code or '%:' in code or '??/' in code:
        bad.append('no ##, %: or lines ending in a backslash')
    text = re.sub(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'', lambda m: m.group(0) if m.group(0)[0] == '"' else ' ', code, flags=re.S)
    for line in re.findall(r'^[ \t]*#[ \t]*(.*)$', text, flags=re.M):
        m = re.fullmatch(r'include\s*(?:<([\w/.]+)>|"([\w/.]+)")\s*', line)
        if m:
            if m.group(1) not in ALLOWED and (m.group(2) or m.group(1)) != 'isvf/Block.hpp':
                bad.append(f'#include of {m.group(1) or m.group(2)} is not allowed')
        elif not re.match(r'(define|undef|if|ifdef|ifndef|else|elif|endif)\b|pragma\s+once', line):
            bad.append(f'#{line.strip()[:40]} is not allowed')
    if re.search(r'__has_include|_Pragma', text):
        bad.append('no __has_include or _Pragma')
    bare = re.sub(r'"[^"\n]*"', ' ', text)
    for w in sorted(set(re.findall(r'[A-Za-z_]\w*', bare))):
        if w in BANNED or w.startswith('__'):
            bad.append(f'the name {w} is not allowed')
    if re.search(r'(?<![\w>])::\s*[A-Za-z_]', bare):
        bad.append('no names from the global namespace (::name)')
    if len(re.findall(r'\bISVF_BLOCK\s*\(', bare)) != 1:
        bad.append('it must end with ISVF_BLOCK(YourClass), once')
    return bad


# ---- building and checking

def clean_env():
    e = {k: v for k, v in os.environ.items() if not k.startswith('AI_KEY_') and k not in ('ANTHROPIC_API_KEY', 'GITHUB_TOKEN')}
    return e


def run(cmd, limit):
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=limit, env=clean_env())
        return p.returncode, p.stdout.decode('utf-8', 'replace')
    except subprocess.TimeoutExpired as e:
        return 1, (e.stdout or b'').decode('utf-8', 'replace') + f'\nstopped after {limit} seconds: it takes far too long'


def configure(src, build, more=()):
    cmd = ['cmake', '-S', str(src), '-B', str(build), f'-DISVF_FRAMEWORK={ROOT.as_posix()}', '-DCMAKE_BUILD_TYPE=Release', *more]
    if shutil.which('ninja'):
        cmd += ['-G', 'Ninja']
    if os.name == 'nt':
        cmd += ['-DCMAKE_CXX_COMPILER=clang-cl', '-DCMAKE_LINKER=lld-link']
    return run(cmd, 300)


def try_build(src, build, name):
    """what is wrong with it, for the one who fixes it; '' when every check passes"""
    shutil.rmtree(src / 'golden', ignore_errors=True)
    code, text = configure(src, build)
    if code:
        return 'CMake stopped:\n' + text[-3000:]
    code, text = run(['cmake', '--build', str(build), '--parallel'], 900)
    if code:
        lines = [l for l in text.split('\n') if re.search(r'error|FAIL', l)] or text.split('\n')[-40:]
        return 'It does not compile:\n' + '\n'.join(lines[:40])[:5000]
    code, text = run(['ctest', '--test-dir', str(build), '--output-on-failure', '-C', 'Release', '--timeout', '600'], 1800)
    print(text)
    if code:
        lines = [l for l in text.split('\n') if re.search(r'FAIL:|worst|cost|\*\*\*|SEGFAULT|stopped', l)]
        return 'These checks fail:\n' + '\n'.join(lines[:60])[:5000]
    return ''


# ---- asking the model

def blocks_of(text):
    j = re.findall(r'```json\s*\n(.*?)```', text, flags=re.S)
    c = re.findall(r'```(?:cpp|c\+\+)\s*\n(.*?)```', text, flags=re.S)
    if not j or not c:
        raise ValueError('the answer must hold one ```json block and one ```cpp block, each whole')
    return json.loads(j[-1]), c[-1]


def example(family):
    d = ROOT / 'examples' / EXAMPLES[family]
    b = json.loads((d / 'block.json').read_text())
    small = {k: b[k] for k in ('name', 'tags', 'params', 'credits')}
    head = re.sub(r'#pragma once\n', '', (d / 'Block.h').read_text())
    code = head + (d / 'Block.cpp').read_text().replace('#include "Block.h"\n', '')
    return '```json\n' + json.dumps(small, indent=1) + '\n```\n\n```cpp\n' + code + '```'


def instructions(family):
    return ((ROOT / 'tools/blockkit/GUIDE.md').read_text() + '\n## include/isvf/Block.hpp\n\n' + (ROOT / 'include/isvf/Block.hpp').read_text() +
            f'\n## An example: {FAMILIES[family]} that passes every check\n\n' + example(family) + '\n')


class Claude:
    """Anthropic's own API, through its Python package"""
    def __init__(self, model, system, key):
        import anthropic
        self.a, self.client = anthropic, anthropic.Anthropic(api_key=key)
        self.model, self.system, self.messages, self.tokens = model or 'claude-opus-5-5', system, [], 0

    def ask(self, text):
        a = self.a
        self.messages.append({'role': 'user', 'content': text})
        more = {}
        if re.match(r'claude-(fable-5-[12]|opus-5|sonnet-5-5)', self.model):  # (if its safeguards decline by mistake, another Claude answers)
            more = {'betas': ['server-side-fallback-2026-07-01'], 'fallbacks': 'default'}
        try:
            with self.client.beta.messages.stream(model=self.model, max_tokens=64000, system=self.system, messages=self.messages,
                                                  thinking={'type': 'adaptive'}, output_config={'effort': 'high'},
                                                  cache_control={'type': 'ephemeral'}, **more) as s:
                m = s.get_final_message()
        except a.AuthenticationError:
            raise Stop('Anthropic did not accept the key. Check it in LiveWire\'s AI settings.')
        except a.PermissionDeniedError:
            raise Stop('This Anthropic key may not use that model.')
        except a.NotFoundError:
            raise Stop(f'Anthropic has no model called {self.model}.')
        except a.RateLimitError:
            raise Stop('Anthropic\'s limit for this key was reached. Try again later.')
        except a.APIStatusError as e:
            if 'credit balance' in str(e):
                raise Stop('The Anthropic account has no credit left. Add some in the Claude Console, under Billing.')
            raise Stop(f'Anthropic answered with an error ({e.status_code}). Try again later.')
        except a.APIConnectionError:
            raise Stop('Anthropic could not be reached. Try again later.')
        self.tokens += m.usage.input_tokens + (m.usage.cache_read_input_tokens or 0) + (m.usage.cache_creation_input_tokens or 0) + m.usage.output_tokens
        if m.stop_reason == 'refusal':
            raise Stop('The model declined to write this block. Describe it in other words.')
        self.messages.append({'role': 'assistant', 'content': m.content})  # (whole: its thinking goes back unchanged)
        return ''.join(b.text for b in m.content if b.type == 'text')


class OpenStyle:
    """OpenRouter and Google: both take the same request"""
    HOSTS = {'openrouter': ('https://openrouter.ai/api/v1/chat/completions', 'OpenRouter', '~z-ai/glm-latest:free'),
             'google': ('https://generativelanguage.googleapis.com/v1beta/openai/chat/completions', 'Google', 'gemini-flash-latest')}

    def __init__(self, provider, model, system, key):
        self.url, self.who, first = self.HOSTS[provider]
        self.model, self.key, self.tokens = model or first, key, 0
        self.messages = [{'role': 'system', 'content': system}]

    def ask(self, text):
        self.messages.append({'role': 'user', 'content': text})
        body = json.dumps({'model': self.model, 'messages': self.messages, 'max_tokens': 32000}).encode()
        q = urllib.request.Request(self.url, body, {'Authorization': 'Bearer ' + self.key, 'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(q, timeout=900) as a:
                d = json.load(a)
        except urllib.error.HTTPError as e:
            why = {400: f'{self.who} did not take the request. The model may not suit it: choose another.', 401: f'{self.who} did not accept the key. Check it in LiveWire\'s AI settings.',
                   402: f'The {self.who} account has no credit left for this model.', 403: f'This {self.who} key may not use that model.',
                   404: f'{self.who} has no model called {self.model}.',
                   429: f'{self.who}\'s limit was reached (free models have a daily one). Try again tomorrow, or choose another model.'}
            raise Stop(why.get(e.code, f'{self.who} answered with an error ({e.code}). Try again later.'))
        except (urllib.error.URLError, TimeoutError, ValueError):
            raise Stop(f'{self.who} could not be reached, or took too long. Try again later.')
        if not d.get('choices'):
            raise Stop(f'{self.who} gave no answer. Try again, or choose another model.')
        self.tokens += (d.get('usage') or {}).get('total_tokens') or 0
        said = d['choices'][0]['message'].get('content') or ''
        self.messages.append({'role': 'assistant', 'content': said or '(nothing)'})
        return said


def model_for(r, system):
    p = r.get('provider', 'anthropic')
    key = os.environ.get('AI_KEY_' + p.upper(), '').strip()
    if not key:
        raise Stop('There is no AI key in the repository yet. Enter it in LiveWire\'s AI settings.')
    if p == 'anthropic':
        return Claude(r.get('model'), system, key)
    if p in OpenStyle.HOSTS:
        return OpenStyle(p, r.get('model'), system, key)
    raise Stop(f'LiveWire does not know the AI provider {p}.')


def write(r, src, make=model_for):
    rounds = max(0, min(10, int(r.get('rounds', 3))))
    ai = make(r, instructions(r['family']))
    ask = f'Write {FAMILIES[r["family"]]} called "{r.get("title") or r["name"]}". What the musician asked for:\n\n{str(r.get("wish", ""))[:4000]}'
    wrong = ''
    for attempt in range(1, rounds + 2):
        print(f'::group::attempt {attempt} of {rounds + 1}', flush=True)
        text = ai.ask(ask)
        try:
            m, code = blocks_of(text)
            b = whole(m, r)
            wrong = '\n'.join(lint(code))
            if wrong:
                wrong = 'The code uses what a block may not:\n' + wrong
        except (ValueError, TypeError, AttributeError, KeyError) as e:
            wrong = f'The answer could not be read: {e}'
        if not wrong:
            shutil.rmtree(src, ignore_errors=True)
            src.mkdir(parents=True)
            (src / 'block.json').write_text(json.dumps(b, indent=1) + '\n')
            (src / 'Block.cpp').write_text(code)
            finish(src, r)
            wrong = try_build(src, OUT.parent / f'build{attempt}', r['name'])
        print(wrong or 'every check passes')
        print('::endgroup::', flush=True)
        if not wrong:
            return attempt, ai.tokens
        ask = wrong + '\n\nFind the cause, fix it, and send both blocks in full again.'
    shutil.rmtree(src, ignore_errors=True)  # (nothing is kept of a block that failed)
    report(False, f'The model could not make a block that passes every check in {rounds + 1} attempt{"s" if rounds else ""}. Allow more fix rounds, choose a stronger '
           'model, or describe something simpler.', attempts=rounds + 1, tokens=ai.tokens, last=wrong)
    sys.exit(1)


def source():
    r = request()
    src = OUT / 'source'
    if r.get('write'):
        attempts, tokens = write(r, src)
        report(True, 'The block is written and passes every check.', attempts=attempts, tokens=tokens)
        return
    own = ROOT / 'my-blocks' / r['name']
    if not (own / 'block.json').is_file():
        raise Stop('The block\'s folder has no block.json.')
    shutil.rmtree(src, ignore_errors=True)
    shutil.copytree(own, src)
    finish(src, r)
    wrong = try_build(src, OUT.parent / 'build1', r['name'])
    if wrong:
        report(False, 'The block does not pass its checks yet.', attempts=1, tokens=0, last=wrong)
        sys.exit(1)
    report(True, 'The block passes every check.', attempts=1, tokens=0)


def build(arch):
    r = request()
    src, name = OUT / 'source', r['name']
    b = OUT.parent / ('build_' + (arch or 'here'))
    if arch:
        code, text = configure(src, b, [f'-DCMAKE_OSX_ARCHITECTURES={arch}'])
        if not code:
            code, text = run(['cmake', '--build', str(b), '--target', name + '_package', '--parallel'], 900)
        wrong = text[-4000:] if code else ''
    else:
        wrong = try_build(src, b, name)
    if wrong:
        report(False, 'The block does not pass its checks on ' + {'darwin': 'macOS', 'win32': 'Windows'}.get(sys.platform, 'Linux') + '.', last=wrong)
        print(wrong)
        sys.exit(1)
    shutil.copytree(b / (name + '.isvfblock'), OUT / 'part' / (name + '.isvfblock'), dirs_exist_ok=True)


def pack(parts):
    name = request()['name']
    to = OUT / 'block' / (name + '.isvfblock')
    for p in parts:
        shutil.copytree(pathlib.Path(p) / (name + '.isvfblock'), to, dirs_exist_ok=True)
    shutil.rmtree(to / 'golden', ignore_errors=True)
    shutil.copytree(OUT / 'source', to / 'source', dirs_exist_ok=True, ignore=shutil.ignore_patterns('golden'))
    shutil.copy(ROOT / 'LICENSE', to / 'source/LICENSE')
    print('\n'.join(str(p.relative_to(to)) for p in sorted(to.rglob('*')) if p.is_file()))


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    try:
        if cmd == 'source':
            source()
        elif cmd == 'build':
            build(sys.argv[2] if len(sys.argv) > 2 else '')
        elif cmd == 'pack':
            pack(sys.argv[2:])
        else:
            sys.exit(__doc__)
    except Stop as e:
        report(False, str(e))
        sys.exit(1)


if __name__ == '__main__':
    main()
