"""Code standards check (docs/standards/code.md CODE-*, docs/standards/logic.md LOGIC-*).

Only the machine-checkable rules with low false positives; the rest are review rules in the docs.

  python -I tools/standards/check_code.py --base origin/main   the files and lines changed since merge-base(base, HEAD),
                                                               staged, unstaged and untracked files included
  python -I tools/standards/check_code.py --all                the whole tree
  python -I tools/standards/check_code.py --write-baseline     the whole tree's violations into tools/standards/baseline_code.txt
  python -I tools/standards/check_code.py --selftest           each rule fires on a bad sample and passes a good one

Output: one `RULE-ID path:line message` line a violation that is not in the baseline, then a summary line.
Exit 1 when any violation is new (not in the baseline). The baseline matches by rule, path and message (not the line number,
so moved lines still match); it only shrinks: fix a listed line, then rerun --write-baseline.
A line that must break a rule says why in a comment on the same line: `// std-ok: LOGIC-04 <why>` (docs/standards/README.md).
Shares its interface with check_data.py and check_art.py (same flags, output and baseline form).
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile

TOOL = "code"
HERE = os.path.dirname(os.path.abspath(__file__))
BASELINE = os.path.join(HERE, "baseline_%s.txt" % TOOL)


# ---------------------------------------------------------------- git and the changed set
def git(root, *args, ok=(0,)):
    r = subprocess.run(["git", "-C", root] + list(args), capture_output=True)
    if r.returncode not in ok:
        raise SystemExit("git %s failed: %s" % (" ".join(args), r.stderr.decode("utf-8", "replace").strip()))
    return r.stdout.decode("utf-8", "replace")


class Ctx:
    """What to check: every file (all=True) or the files and lines changed since the merge base."""

    def __init__(self, root, base=None):
        self.root = root
        self.mb = None              # merge-base commit (None: whole tree)
        self.files = {}             # path -> set of changed line numbers, or None = every line
        self.new = set()            # paths not in the merge base (added or untracked)
        self._text = {}
        if base is None:
            listed = git(root, "ls-files", "-z").split("\0") + git(root, "ls-files", "-z", "--others", "--exclude-standard").split("\0")
            for p in listed:
                if p and os.path.isfile(os.path.join(root, p)):
                    self.files[p] = None
            return
        self.mb = git(root, "merge-base", base, "HEAD").strip()
        status = git(root, "diff", "--name-status", "-M", "-z", self.mb)
        parts = [x for x in status.split("\0") if x != ""]
        i = 0
        while i < len(parts):
            st = parts[i]
            if st[0] in "RC":
                path = parts[i + 2]; i += 3
            else:
                path = parts[i + 1]; i += 2
            if st[0] == "D" or not os.path.isfile(os.path.join(root, path)):
                continue
            if st[0] == "A":
                self.new.add(path); self.files[path] = None
            else:
                self.files[path] = set()
        cur = None
        for line in git(root, "-c", "core.quotepath=off", "diff", "-U0", "-M", "--no-color", self.mb).splitlines():
            if line.startswith("+++ "):
                cur = line[6:] if line.startswith("+++ b/") else None
            elif line.startswith("@@") and cur in self.files and self.files[cur] is not None:
                m = re.match(r"@@ -\S+ \+(\d+)(?:,(\d+))? @@", line)
                a, n = int(m.group(1)), int(m.group(2) or "1")
                self.files[cur].update(range(a, a + n))
        for p in git(root, "ls-files", "-z", "--others", "--exclude-standard").split("\0"):
            if p and os.path.isfile(os.path.join(root, p)):
                self.new.add(p); self.files[p] = None

    @property
    def whole(self):
        return self.mb is None

    def subject(self, path):
        """A file-level rule applies: the file is new, or the whole tree is checked."""
        return self.whole or path in self.new

    def touched(self, path, n):
        lines = self.files.get(path, ())
        return lines is None or n in lines

    def changed(self, pred):
        return [p for p in self.files if pred(p)]

    def read(self, path):
        if path not in self._text:
            try:
                b = open(os.path.join(self.root, path), "rb").read()
            except OSError:
                b = None
            self._text[path] = b
        return self._text[path]

    def text(self, path):
        b = self.read(path)
        return None if b is None else b.decode("utf-8-sig", "replace")

    def base_text(self, path):
        if self.mb is None:
            return None
        r = subprocess.run(["git", "-C", self.root, "show", "%s:%s" % (self.mb, path)], capture_output=True)
        return r.stdout.decode("utf-8-sig", "replace") if r.returncode == 0 else None

    def tree(self, pred):
        """Every file of the working tree (tracked and untracked) matching pred, for whole-repo invariants."""
        if not hasattr(self, "_tree"):
            listed = git(self.root, "ls-files", "-z").split("\0") + git(self.root, "ls-files", "-z", "--others", "--exclude-standard").split("\0")
            self._tree = sorted({p for p in listed if p and os.path.isfile(os.path.join(self.root, p))})
        return [p for p in self._tree if pred(p)]


# ---------------------------------------------------------------- C# lines: code without comments and strings, the strings
class Line:
    __slots__ = ("n", "raw", "code", "strs", "comment", "pp")

    def __init__(self, n, raw):
        self.n, self.raw, self.code, self.strs, self.comment, self.pp = n, raw, "", [], "", ""


def lex_cs(text):
    """Per line: code (strings blanked to "", comments removed), the string contents, the comment text, and the preprocessor line."""
    out, in_block, verb = [], False, None  # verb: the open verbatim string's text so far
    for n, raw in enumerate(text.split("\n"), 1):
        raw = raw.rstrip("\r")
        L = Line(n, raw)
        code, com, i, m = [], [], 0, len(raw)
        if not in_block and verb is None and raw.lstrip().startswith("#"):
            L.pp = raw.strip(); out.append(L); continue
        while i < m:
            c = raw[i]
            if in_block:
                j = raw.find("*/", i)
                if j < 0:
                    com.append(raw[i:]); i = m; break
                com.append(raw[i:j]); i = j + 2; in_block = False; code.append(" "); continue
            if verb is not None:
                if c == '"':
                    if raw.startswith('""', i):
                        verb.append('"'); i += 2; continue
                    L.strs.append("".join(verb)); verb = None; code.append('""'); i += 1; continue
                verb.append(c); i += 1; continue
            if raw.startswith("//", i):
                com.append(raw[i + 2:]); break
            if raw.startswith("/*", i):
                in_block = True; i += 2; continue
            if c == "'":
                j = i + 1
                if j < m and raw[j] == "\\":
                    j += 2
                    while j < m and raw[j] != "'":
                        j += 1
                else:
                    j += 1
                if j < m and raw[j] == "'":
                    code.append("' '"); i = j + 1; continue
                code.append(c); i += 1; continue
            if c == '"':
                pre = raw[max(0, i - 2):i]
                verbatim = pre.endswith("@") or pre in ("@$", "$@")
                interp = pre.endswith("$") or pre in ("@$", "$@")
                if verbatim and not interp:
                    verb = []; i += 1; continue
                s, depth, j = [], 0, i + 1
                while j < m:
                    d = raw[j]
                    if depth == 0:
                        if d == "\\" and not verbatim:
                            s.append(raw[j:j + 2]); j += 2; continue
                        if d == '"':
                            if verbatim and raw.startswith('""', j):
                                s.append('"'); j += 2; continue
                            break
                        if interp and raw.startswith("{{", j):
                            s.append("{"); j += 2; continue
                        if interp and raw.startswith("}}", j):
                            s.append("}"); j += 2; continue
                        if interp and d == "{":
                            depth = 1; code.append(" "); j += 1; continue
                        s.append(d); j += 1; continue
                    # inside an interpolation hole: code, nested strings skipped
                    if d == '"':
                        k = j + 1
                        while k < m and raw[k] != '"':
                            k += 2 if raw[k] == "\\" else 1
                        code.append('""'); j = k + 1; continue
                    if d == "{":
                        depth += 1
                    elif d == "}":
                        depth -= 1
                        if depth == 0:
                            code.append(" "); j += 1; continue
                    code.append(d); j += 1
                L.strs.append("".join(s)); code.append('""'); i = j + 1; continue
            code.append(c); i += 1
        if verb is not None:
            verb.append("\n")
        L.code, L.comment = "".join(code), " ".join(com)
        out.append(L)
    return out


def ns21_lines(lines, path):
    """The lines the netstandard2.1 builds compile: src/ skips `#if !UNITY_SHIM` bodies and the `#else` of `#if UNITY_SHIM`.
    core/ never defines UNITY_SHIM and always builds for netstandard2.1, so every core line counts."""
    if not path.startswith("src/"):
        return lines
    keep, stack = [], []  # stack of 'net6' (skipped), 'ns21', 'any'
    for L in lines:
        if L.pp:
            w = L.pp.split()
            d = w[0]
            cond = re.sub(r"//.*", "", " ".join(w[1:])).strip()
            if d == "#if":
                stack.append("net6" if re.fullmatch(r"!\s*UNITY_SHIM", cond) else "ns21" if cond == "UNITY_SHIM" else "any")
            elif d in ("#elif", "#else") and stack:
                top = stack[-1]
                stack[-1] = "ns21" if top == "net6" and d == "#else" else "net6" if top == "ns21" else top
            elif d == "#endif" and stack:
                stack.pop()
            continue
        if "net6" not in stack:
            keep.append(L)
    return keep


def suppressed(L, rule):
    return re.search(r"std-ok:\s*[A-Z]+-\d+", L.comment or "") and re.search(r"std-ok:[^\n]*\b%s\b" % re.escape(rule), L.comment)


# ---------------------------------------------------------------- the rules
class V:
    def __init__(self, rule, path, n, msg):
        self.rule, self.path, self.n, self.msg = rule, path, n, msg

    def key(self):
        return (self.rule, self.path, self.msg)

    def __str__(self):
        return "%s %s:%d %s" % (self.rule, self.path, self.n, self.msg)


def is_cs(p):
    return p.endswith(".cs") and (p.startswith("core/") or p.startswith("src/")) and not p.startswith("core/parity/")


TEST_RE = re.compile(r"^src/(?:.*/)?[^/]*Test[^/]*\.cs$|^src/(?:PatternPreviewDump|PatternSeqDump|SkillGen)\.cs$")  # tools/deploy_request.py


def is_test(p):
    return bool(TEST_RE.match(p))


def short(s, n=70):
    s = " ".join(s.split())
    return s if len(s) <= n else s[:n - 3] + "..."


CORE_ENGINE = re.compile(r"\busing\s+Microsoft\.Xna|\bUnityEngine\b|\bSpriteBatch\b|\bTexture2D\b|\bRenderTarget2D\b|\bGraphicsDevice\b"
                         r"|\bFontStashSharp\b|\bDllImport\b|\bSystem\.Windows\b|\bSoundEffect\b|\bGfx\.|\bBrawlerGame\b")
PARTIAL = re.compile(r"\b((?:(?:public|internal|private|static|sealed|abstract)\s+)*)partial\s+class\s+(World|Session|BrawlerGame|SelfTest)\b")
PARTIAL_WANT = {"World": ("core/", {"sealed"}), "Session": ("core/", {"sealed"}), "BrawlerGame": ("src/", {"sealed"}), "SelfTest": ("src/", {"static"})}
ENUM_ORDER = re.compile(r"(?<![=<>])[<>]=?\s*(EnemyKind|SkillId|SetId|UniqueId)\.\w+|\b(EnemyKind|SkillId|SetId|UniqueId)\.\w+\s*(?:<=?|>=?)(?!>)")
UI_FILE = re.compile(r"^src/(?:.*/)?(?:\w*Ui|Menus)\.cs$")
UI_COLOR = re.compile(r"\bnew\s+Color\s*\(\s*\d")
CONSOLE = re.compile(r"\bConsole\.(?:Write|WriteLine|Error|Out)\b")
# a control slot's shown name or icon rebuilt from the weapon's own tables instead of what the slot wears (World.SlotSkill,
# core/SkillSlotShow.cs; docs/plans/2026-12-07-skill-face.md)
SLOT_FACE = re.compile(r"\bUlt\.(?:Name|Icon)\s*\(|\bEvadeName\s*\(|\bShiftName\s*\(\s*lo\.Offhand\b")
SLOT_FACE_OK = {"src/FxDump.cs"}  # the fxtool's per-weapon dump label, not a slot
CONSOLE_OK = {"core/Session.cs", "core/Meta.cs", "core/PlanetSave.cs", "core/BuildSim.cs", "core/ResonanceGuard.cs"}  # Log; the save's IO; the tool reports
APPEND_ONLY = ("EnemyKind", "SkillId", "SetId", "UniqueId", "Base", "Element", "Slot", "TSlot")
NS21 = [
    (r"\bZLibStream\b", "ZLibStream is .NET 6 (DeflateStream + the zlib header by hand: src/FloorGenTests.cs #if UNITY_SHIM)"),
    (r"\bOperatingSystem\.Is\w+", "OperatingSystem.* is .NET 5 (split with #if UNITY_SHIM)"),
    (r"\bRandom\.Shared\b", "Random.Shared is .NET 6 (and unseeded)"),
    (r"\b(?:ArgumentNullException|ArgumentException|ArgumentOutOfRangeException|ObjectDisposedException)\.Throw\w*", "Throw helpers are .NET 6+ (throw new ...)"),
    (r"\bEnum\.(?:GetValues|GetNames)\s*<", "Enum.GetValues<T>/GetNames<T> are .NET 5 (SlateBrawler.Enums)"),
    (r"\bEnum\.IsDefined\s*\(\s*[^,()]+\)", "generic Enum.IsDefined(value) is .NET 5 (Enums.IsDefined)"),
    (r"\bMathF\.Tau\b", "MathF.Tau is .NET 5 (MathHelper.TwoPi)"),
    (r"\bStringSplitOptions\.TrimEntries\b", "TrimEntries is .NET 5 (Trim() each part)"),
    (r"\bConvert\.(?:To|From)HexString\b|\b(?:SHA256|SHA1|MD5)\.HashData\b", ".NET 5 hashing/hex helper (not in netstandard2.1)"),
    (r"\bMathF\.CopySign\b", "MathF.CopySign is not in netstandard2.1 (core/Compat/Polyfills.cs)"),
    (r"\.(?:DistinctBy|UnionBy|ExceptBy|IntersectBy)\s*\(", "*By LINQ operators are .NET 6"),
    (r"\b(?:DateOnly|TimeOnly|PeriodicTimer|NativeMemory|CollectionsMarshal)\b", ".NET 6 type (not in netstandard2.1)"),
    (r"\bEnvironment\.Process(?:Id|Path)\b", "Environment.ProcessId/ProcessPath are .NET 5/6"),
    (r"\.(?:ReplaceLineEndings|TryGetNonEnumeratedCount|NextInt64)\s*\(", ".NET 6 member (not in netstandard2.1)"),
    (r"\bStopwatch\.GetElapsedTime\b|\bArray\.MaxLength\b", ".NET 6/7 member (not in netstandard2.1)"),
    (r"\.Order(?:Descending)?\s*\(\s*\)", "Order()/OrderDescending() are .NET 7"),
]
NS21 = [(re.compile(p), m) for p, m in NS21]


def stubbed(text, tok):
    """The file declares its own stand-in type of that name (src/BrawlerGame.cs `#if UNITY_SHIM static class OperatingSystem`)."""
    t = re.match(r"\.?(\w+)", tok)
    return bool(t) and re.search(r"\b(?:class|struct)\s+%s\b" % t.group(1), text) is not None


ONE_STEP = re.compile(r"(?<![\w.])1(?:\.0)?f?\s*/\s*60(?:\.0)?f?\b|\b0\.01666")
HP_SUB = re.compile(r"\.Hp\s*-=")
NONDET = re.compile(r"\bnew\s+Random\s*\(\s*\)|\bRandom\.Shared\b|\bDateTime\.(?:Now|UtcNow|Today)\b|\bEnvironment\.TickCount|\bGuid\.NewGuid\b|\bStopwatch\b")
TEST_DECL = re.compile(r"^\s{4}(?:(?:internal|public|private|static)\s+)+(?:void|int|bool|float|double|string)\s+(\w+Tests)\s*\(")


def method_span(lines, name):
    """(first, last) line numbers of a member method `name` (a declaration at 4-space indent, up to the next one)."""
    # the return type starts at the 4-space indent (a call deeper in, `        ApplyHit(hb, t);`, is not a declaration)
    decl = re.compile(r"^\s{4}(?:(?:internal|public|private|static|protected|override|virtual)\s+)*[\w<>\[\],.?][\w<>\[\],.? ]*\s+%s\s*\(" % name)
    nxt = re.compile(r"^\s{4}(?:internal|public|private|static|protected|override|virtual|void|bool|int|float|[A-Z]\w*)\b[^=;]*\(")
    a = None
    for L in lines:
        if a is None and decl.match(L.code):
            a = L.n
        elif a is not None and L.n > a and nxt.match(L.code) and not L.code.startswith("     "):
            return a, L.n - 1
    return (a, len(lines)) if a else (0, -1)


def enum_members(text, name):
    m = re.search(r"\benum\s+%s\b[^{]*\{" % name, text)
    if not m:
        return None, 0
    body = text[m.end():text.find("}", m.end())]
    body = re.sub(r"//[^\n]*", "", re.sub(r"/\*.*?\*/", "", body, flags=re.S))
    names = [re.match(r"\s*(\w+)", x).group(1) for x in body.split(",") if re.match(r"\s*\w", x)]
    return names, text[:m.start()].count("\n") + 1


def boss_pats(text):
    """{key: [anim, ...]} for each `new BossPat[]` table: key `[EnemyKind.X]` or the `static BossDef X()` it sits in."""
    out, lines = {}, text.split("\n")
    for i, l in enumerate(lines):
        if "new BossPat[]" not in l:
            continue
        k = re.search(r"\[EnemyKind\.(\w+)\]", l) or re.search(r"\bBossDef\s+(\w+)\s*\(", l)
        key = k.group(1) if k else "table@%d" % (i + 1)
        anims = []
        for l2 in lines[i + 1:]:
            s = l2.strip()
            if s.startswith("}"):
                break
            m = re.match(r'new\s*\(\s*"(\w+)"', s)
            if m:
                anims.append(m.group(1))
        out[key] = (anims, i + 1)
    return out


def glob_re(pat):  # tools/deploy_request.py
    out, i = "", 0
    while i < len(pat):
        if pat.startswith("**", i):
            out += ".*"; i += 2
        elif pat[i] == "*":
            out += "[^/]*"; i += 1
        elif pat[i] == "?":
            out += "[^/]"; i += 1
        else:
            out += re.escape(pat[i]); i += 1
    return re.compile(("^(?:.*/)?" if "/" not in pat else "^") + out + "$")


def deploy_areas(text):
    """(path regexes, [(flag, line)] of the `tests` lines, {flag} of the `secs` lines)."""
    res, tests, secs = [], [], set()
    for n, raw in enumerate(text.split("\n"), 1):
        f = raw.split("#", 1)[0].split()
        if not f:
            continue
        if f[0] == "paths":
            res += [glob_re(p) for p in f[1:]]
        elif f[0] == "tests":
            tests += [(x, n) for x in f[1:]]
        elif f[0] == "secs" and len(f) == 3:
            secs.add(f[1])
    return res, tests, secs


def check(ctx):
    vs = []

    def add(rule, path, n, msg, L=None):
        if L is not None and suppressed(L, rule):
            return
        vs.append(V(rule, path, n, msg))

    cs = [p for p in ctx.files if is_cs(p)]
    core_names = {}
    for p in ctx.tree(lambda p: p.startswith("core/") and p.endswith(".cs") and not p.startswith("core/parity/")):
        core_names.setdefault(os.path.basename(p), p)
    lex = {}
    for p in cs:
        b = ctx.read(p)
        try:
            b.decode("utf-8")
        except UnicodeDecodeError as e:
            add("CODE-04", p, b[:e.start].count(b"\n") + 1, "not UTF-8 (saved in another encoding; PowerShell Set-Content does this)")
        text = ctx.text(p)
        lines = lex_cs(text)
        lex[p] = lines
        sub = ctx.subject(p)
        # ---- CODE-03 file names and places; CODE-04 file head ----
        if sub:
            base = os.path.basename(p)
            if p.startswith("src/") and base in core_names and not is_test(p):
                add("CODE-03", p, 1, "same file name as %s: name a drawing file <Feature>Draw.cs, a screen <Feature>Ui.cs" % core_names[base])
            if base.endswith("Tests.cs") and not p.startswith("src/"):
                add("CODE-03", p, 1, "a test file lives in src/ (static partial class SelfTest)")
            if base.endswith("Tests.cs") and p.startswith("src/") and not re.search(r"\bstatic\s+partial\s+class\s+SelfTest\b", text):
                add("CODE-03", p, 1, "a *Tests.cs file holds static partial class SelfTest")
            if b.startswith(b"\xef\xbb\xbf"):
                add("CODE-04", p, 1, "UTF-8 with a BOM: save without it")
            first = next((L for L in lines if L.raw.strip() and not L.raw.startswith("using ") and not L.pp), None)
            if first is None or not re.match(r"^namespace\s+SlateBrawler(?:\.\w+)*\s*;\s*$", first.raw):
                add("CODE-04", p, first.n if first else 1, "the first line after the usings is `namespace SlateBrawler;` (file-scoped)")
            else:
                nxt = next((L for L in lines if L.n > first.n and L.raw.strip()), None)
                if nxt is None or not nxt.raw.lstrip().startswith("//"):
                    add("CODE-04", p, nxt.n if nxt else first.n, "a header comment (what this file is, its plan or design doc) comes before the first declaration")
        for L in lines:
            if not ctx.touched(p, L.n) or L.pp:
                continue
            c = L.code
            # ---- CODE-01 core/ has no engine or drawing ----
            if p.startswith("core/"):
                m = CORE_ENGINE.search(c)
                if m:
                    add("CODE-01", p, L.n, "core/ is engine-free rules: '%s' belongs in src/ (ask the host through core/Host.cs)" % m.group(0).strip(), L)
            # ---- CODE-02 the partial classes ----
            for m in PARTIAL.finditer(c):
                mods, cls = set(m.group(1).split()), m.group(2)
                where, want = PARTIAL_WANT[cls]
                if not p.startswith(where):
                    add("CODE-02", p, L.n, "partial class %s lives in %s" % (cls, where), L)
                elif not want <= mods or (cls != "SelfTest" and "static" in mods):
                    add("CODE-02", p, L.n, "declare it `%s partial class %s`" % (" ".join(sorted(want)), cls), L)
            # ---- CODE-05 classify by data, not by enum order; UI colours are toks ----
            m = ENUM_ORDER.search(c)
            if m:
                add("CODE-05", p, L.n, "classification by enum order (%s): use a flag or a data column" % short(m.group(0), 40), L)
            if UI_FILE.match(p) and UI_COLOR.search(c) and not re.search(r"\b(?:static\s+readonly|const)\s+Color\b", c):
                add("CODE-05", p, L.n, "colour literal in UI code: use a Ui colour tok (src/Ui.cs), add the tok first", L)
            m = SLOT_FACE.search(c) if p.startswith("src/") and not is_test(p) and p not in SLOT_FACE_OK else None
            if m:
                add("CODE-05", p, L.n, "a slot's name or icon from the weapon's tables (%s): read World.SlotSkill / SkillBook.Shown and SkillBook.IconOf (core/SkillSlotShow.cs)" % short(m.group(0), 30), L)
            # ---- CODE-09 logging ----
            if p.startswith("core/") and p not in CONSOLE_OK and CONSOLE.search(c):
                add("CODE-09", p, L.n, "Console in core: a run event is Events.Add(\"<area> <what>\") or Session.Log", L)
            # ---- LOGIC-01 one step is Session.Dt ----
            if p.startswith("core/") and p != "core/Session.cs" and ONE_STEP.search(c):
                add("LOGIC-01", p, L.n, "a literal 1/60 step: use Session.Dt (or the dt passed in)", L)
            # ---- LOGIC-04 one damage path ----
            if p.startswith("core/") and HP_SUB.search(c):
                if p == "core/Combat.cs":
                    if "_apply" not in lex:
                        lex["_apply"] = method_span(lines, "ApplyHit")
                    a, z = lex["_apply"]
                    if a <= L.n <= z:
                        continue
                add("LOGIC-04", p, L.n, "HP taken outside ApplyHit: a blow is a Hitbox (World.ApplyHit); a tick says why (std-ok)", L)
            # ---- LOGIC-05 determinism ----
            if p.startswith("core/"):
                m = NONDET.search(c)
                if m:
                    add("LOGIC-05", p, L.n, "not seeded / wall clock in the rules: '%s' (seed a Random, time is the step's dt)" % m.group(0), L)
        # ---- CODE-11 netstandard2.1 ----
        for L in ns21_lines(lines, p):
            if not ctx.touched(p, L.n) or L.pp:
                continue
            for rx, msg in NS21:
                m = rx.search(L.code)
                if m and not stubbed(text, m.group(0)):
                    add("CODE-11", p, L.n, msg, L)

    # ---- CODE-10 save and indices: the profile version and the append-only enums (needs a base) ----
    if not ctx.whole:
        for p in cs:
            head, old = ctx.text(p), ctx.base_text(p)
            if old is None:
                continue
            for name in APPEND_ONLY:
                a, _ = enum_members(old, name)
                b, n = enum_members(head, name)
                if a and b is not None and b[:len(a)] != a:
                    first = next((x for x, y in zip(a, b + [None] * len(a)) if x != y), a[-1])
                    add("CODE-10", p, n, "enum %s is append-only (indices, ranges, tests): '%s' moved or removed" % (name, first))
            if p == "core/Meta.cs":
                mo, mh = re.search(r"ProfileVersion\s*=\s*(\d+)", old), re.search(r"ProfileVersion\s*=\s*(\d+)", head)
                if mo and mh and int(mh.group(1)) > int(mo.group(1)):
                    v = int(mh.group(1))
                    if not re.search(r"Version\s*<\s*%d\b" % v, head):
                        add("CODE-10", p, head[:mh.start()].count("\n") + 1, "ProfileVersion %d without its `if (p.Version < %d) Migrate...()` step" % (v, v))
            # ---- LOGIC-07 a boss's pattern table is append-only ----
            if p.startswith("core/") and "new BossPat[]" in old:
                po, ph = boss_pats(old), boss_pats(head)
                for k, (anims, _) in po.items():
                    if k in ph and ph[k][0][:len(anims)] != anims:
                        new_list, n = ph[k]
                        first = next((x for x, y in zip(anims, new_list + [None] * len(anims)) if x != y), anims[-1])
                        add("LOGIC-07", p, n, "%s's BossPat table is append-only (the index is the pattern id): '%s' moved or removed" % (k, first))

    # ---- CODE-13 tests registered; deploy areas cover game files ----
    selftest = ctx.text("src/SelfTest.cs") or ""
    flags = set(re.findall(r'new\s*\(\s*"(--[\w-]+)"', selftest))
    areas_text = ctx.text("data/deploy_areas.txt") or ""
    res, tests, secs = deploy_areas(areas_text)
    touched_tests = ctx.whole or any(p == "src/SelfTest.cs" or p.endswith("Tests.cs") and p.startswith("src/") for p in ctx.files)
    if touched_tests:
        srcs = {p: ctx.text(p) for p in ctx.tree(lambda p: p.startswith("src/") and p.endswith(".cs"))}
        allsrc = "\n".join(re.sub(r"//[^\n]*", "", t) for t in srcs.values())
        for p, t in srcs.items():
            if not p.endswith("Tests.cs"):
                continue
            for n, l in enumerate(t.split("\n"), 1):
                m = TEST_DECL.match(l)
                if m and len(re.findall(r"\b%s\s*\(" % m.group(1), allsrc)) < 2:
                    add("CODE-13", p, n, "%s() is never run: call it in SelfTest.FullSuite and a --<area>-only row" % m.group(1))
    if ctx.whole or any(p in ("src/SelfTest.cs", "data/deploy_areas.txt") for p in ctx.files):
        for f, n in tests:
            if f not in flags:
                add("CODE-13", "data/deploy_areas.txt", n, "tests %s: no such subset row in src/SelfTest.cs Subsets" % f)
            elif f not in secs:
                add("CODE-13", "data/deploy_areas.txt", n, "tests %s: no `secs %s <seconds>` line (measure it: tools/selftest_subsets.sh)" % (f, f))
    for p in cs:
        if ctx.subject(p) and not is_test(p) and res and not any(r.match(p) for r in res):
            add("CODE-13", p, 1, "no deploy area lists this file: add it to an area's paths in data/deploy_areas.txt")
    return vs


# ---------------------------------------------------------------- baseline, output
def load_baseline(path):
    out = {}
    if not os.path.isfile(path):
        return out
    for raw in open(path, encoding="utf-8"):
        m = re.match(r"^(\S+) (\S+?):(\d+) (.*)$", raw.rstrip("\r\n"))
        if m:
            k = (m.group(1), m.group(2), m.group(4))
            out[k] = out.get(k, 0) + 1
    return out


def report(vs, baseline, out=sys.stdout, show_baseline=False):
    left, new, old = dict(baseline), [], []
    for v in sorted(vs, key=lambda v: (v.path, v.n, v.rule)):
        if left.get(v.key(), 0) > 0:
            left[v.key()] -= 1; old.append(v)
        else:
            new.append(v)
    for v in new:
        print(v, file=out)
    if show_baseline:
        for v in old:
            print("(baseline) %s" % v, file=out)
    return new, old


def write_baseline(path, vs, root):
    head = git(root, "rev-parse", "--short", "HEAD").strip()
    counts = {}
    for v in vs:
        counts[v.rule] = counts.get(v.rule, 0) + 1
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("# check_%s.py baseline: the whole tree's violations at %s (docs/standards/README.md). It only shrinks: fix a\n" % (TOOL, head))
        f.write("# listed line, then `python -I tools/standards/check_%s.py --write-baseline`. Matched by rule, path and message.\n" % TOOL)
        f.write("# counts: %s\n" % ", ".join("%s %d" % kv for kv in sorted(counts.items())))
        for v in sorted(vs, key=lambda v: (v.rule, v.path, v.n)):
            f.write("%s\n" % v)
    return counts


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--base", help="check only what changed since merge-base(BASE, HEAD)")
    ap.add_argument("--all", action="store_true", help="check the whole tree")
    ap.add_argument("--write-baseline", action="store_true", help="write the whole tree's violations to the baseline")
    ap.add_argument("--show-baseline", action="store_true", help="also print the violations the baseline holds")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--root", help="repository root (default: the git top level of the current folder)")
    ap.add_argument("--baseline", default=BASELINE)
    a = ap.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    if a.selftest:
        return selftest()
    root = a.root or git(os.getcwd(), "rev-parse", "--show-toplevel").strip()
    if a.write_baseline:
        vs = check(Ctx(root))
        counts = write_baseline(a.baseline, vs, root)
        print("check_%s: baseline written, %d violations: %s" % (TOOL, len(vs), ", ".join("%s %d" % kv for kv in sorted(counts.items()))))
        return 0
    if not a.all and not a.base:
        ap.error("give --base <ref> or --all")
    ctx = Ctx(root, None if a.all else a.base)
    vs = check(ctx)
    new, old = report(vs, load_baseline(a.baseline), show_baseline=a.show_baseline)
    scope = "whole tree" if ctx.whole else "base %s @ %s" % (a.base, ctx.mb[:9])
    print("check_%s: %d new, %d in baseline; %d files (%s)" % (TOOL, len(new), len(old), len(ctx.files), scope))
    return 1 if new else 0


# ---------------------------------------------------------------- selftest: a scratch repo, a bad and a good sample per rule
def selftest():
    tmp = tempfile.mkdtemp(prefix="check_code_")
    ok = [True]

    def w(path, text):
        full = os.path.join(tmp, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)

    def run(base):
        return check(Ctx(tmp, base))

    def expect(name, vs, rule, path, fires):
        got = [v for v in vs if v.rule == rule and v.path == path]
        if bool(got) != fires:
            ok[0] = False
            print("FAIL %s: %s on %s %s (%s)" % (name, rule, path, "did not fire" if fires else "fired", "; ".join(map(str, got)) or "-"))
        else:
            print("pass %s: %s %s" % (name, rule, "fires" if fires else "quiet"))

    try:
        g = lambda *a: git(tmp, *a)
        g("init", "-q"); g("config", "user.email", "t@t"); g("config", "user.name", "t"); g("config", "core.autocrlf", "false")
        hdr = "namespace SlateBrawler;\n\n// what this file is (docs/plans/x.md)\n"
        w("core/Enemies.cs", hdr + "enum EnemyKind { Grunt, Bat, Golem }\nsealed partial class World\n{\n}\n")
        w("core/Bosses.cs", hdr + "sealed partial class World\n{\n    static readonly Dictionary<EnemyKind, BossDef> D = new()\n    {\n"
          "        [EnemyKind.Golem] = new(1, new BossPat[]\n        {\n            new(\"smash\", Near: 1),\n            new(\"sweep\", Near: 1),\n        }),\n    };\n}\n")
        w("core/Meta.cs", hdr + "static partial class Meta\n{\n    public const int ProfileVersion = 3;\n    static void L(P p) { if (p.Version < 3) M3(); }\n}\n")
        w("core/Combat.cs", hdr + "sealed partial class World\n{\n    public void ApplyHit(Hitbox hb, Actor t)\n    {\n        t.Hp -= dmg;\n    }\n"
          "    void Other()\n    {\n    }\n}\n")
        w("core/Hud.cs", hdr + "sealed partial class World\n{\n}\n")
        w("src/SelfTest.cs", hdr + "static partial class SelfTest\n{\n    static readonly Subset[] Subsets =\n    {\n        new(\"--a-only\", X, () => { ATests(); }),\n    };\n"
          "    static int FullSuite() { ATests(); return 0; }\n}\n")
        w("src/ATests.cs", hdr + "static partial class SelfTest\n{\n    static void ATests()\n    {\n    }\n}\n")
        w("data/deploy_areas.txt", "# areas\narea a A\npaths core/** src/**\ntests --a-only\nsecs --a-only 1\n")
        g("add", "-A"); g("commit", "-qm", "base")
        base = g("rev-parse", "HEAD").strip()
        expect("clean base", run(base), "CODE-04", "core/Hud.cs", False)
        for r in ("CODE-01", "CODE-02", "CODE-03", "CODE-04", "CODE-05", "CODE-09", "CODE-10", "CODE-11", "CODE-13", "LOGIC-01", "LOGIC-04", "LOGIC-05", "LOGIC-07"):
            if any(v.rule == r for v in run(None)):
                ok[0] = False; print("FAIL clean tree: %s fired on the good samples: %s" % (r, [str(v) for v in run(None) if v.rule == r]))
        print("pass clean tree: no rule fires on the good samples (--all)")

        # bad samples, one per rule (changed lines on tracked files, new files untracked)
        w("core/Hud.cs", hdr + "using Microsoft.Xna.Framework.Graphics;\nsealed partial class World\n{\n"
          "    void A() { if (k >= EnemyKind.Golem) Console.WriteLine(\"x\"); var r = new Random(); float s = 1 / 60f; e.Hp -= 3; }\n"
          "    void B() { var x = Enum.GetValues<EnemyKind>(); e.Hp -= 1; } // std-ok: LOGIC-04 a poison tick\n}\n")
        w("core/DaggerMark.cs", hdr + "partial class World\n{\n}\n")  # new file: missing sealed
        w("core/NoHead.cs", "namespace SlateBrawler\n{\n}\n")
        w("core/NoComment.cs", "namespace SlateBrawler;\n\nsealed partial class World\n{\n}\n")
        w("src/Hud.cs", hdr + "sealed partial class BrawlerGame\n{\n}\n")
        w("src/QuestUi.cs", hdr + "sealed partial class BrawlerGame\n{\n    static readonly Color Ok = new Color(1, 2, 3);\n    void D() { var c = new Color(200, 10, 10); }\n}\n")
        w("src/Shim.cs", hdr + "sealed partial class BrawlerGame\n{\n#if !UNITY_SHIM\n    bool W => OperatingSystem.IsWindows();\n#else\n    bool W => false;\n#endif\n"
          "    bool Z => OperatingSystem.IsLinux();\n}\n")
        w("src/BTests.cs", hdr + "static partial class SelfTest\n{\n    static void BTests()\n    {\n    }\n}\n")
        w("src/SlotBar.cs", hdr + "sealed partial class BrawlerGame\n{\n    string A(World w) => w.SlotSkill(KitSlot.Q).Name;\n    string B(Base b) => Ult.Name(b);\n}\n")
        w("core/CTests.cs", hdr + "static partial class SelfTest\n{\n}\n")
        w("core/Enemies.cs", hdr + "enum EnemyKind { Grunt, Golem, Bat }\nsealed partial class World\n{\n}\n")
        w("core/Bosses.cs", hdr + "sealed partial class World\n{\n    static readonly Dictionary<EnemyKind, BossDef> D = new()\n    {\n"
          "        [EnemyKind.Golem] = new(1, new BossPat[]\n        {\n            new(\"leap\", Near: 1),\n            new(\"smash\", Near: 1),\n            new(\"sweep\", Near: 1),\n        }),\n    };\n}\n")
        w("core/Meta.cs", hdr + "static partial class Meta\n{\n    public const int ProfileVersion = 4;\n    static void L(P p) { if (p.Version < 3) M3(); }\n}\n")
        w("data/deploy_areas.txt", "# areas\narea a A\npaths core/** src/SelfTest.cs src/*Tests.cs src/Hud.cs src/QuestUi.cs\ntests --a-only --b-only\nsecs --a-only 1\n")
        vs = run(base)
        expect("engine type in core", vs, "CODE-01", "core/Hud.cs", True)
        expect("partial World without sealed", vs, "CODE-02", "core/DaggerMark.cs", True)
        expect("src file named as a core file", vs, "CODE-03", "src/Hud.cs", True)
        expect("test file outside src", vs, "CODE-03", "core/CTests.cs", True)
        expect("block namespace", vs, "CODE-04", "core/NoHead.cs", True)
        expect("no header comment", vs, "CODE-04", "core/NoComment.cs", True)
        expect("enum-order classification", vs, "CODE-05", "core/Hud.cs", True)
        expect("UI colour literal (the tok line passes)", vs, "CODE-05", "src/QuestUi.cs", True)
        expect("slot name rebuilt from the weapon's tables", vs, "CODE-05", "src/SlotBar.cs", True)
        expect("Console in core", vs, "CODE-09", "core/Hud.cs", True)
        expect("enum reordered", vs, "CODE-10", "core/Enemies.cs", True)
        expect("profile version without migration", vs, "CODE-10", "core/Meta.cs", True)
        expect("net6 API in core", vs, "CODE-11", "core/Hud.cs", True)
        expect("net6 API outside #if !UNITY_SHIM", vs, "CODE-11", "src/Shim.cs", True)
        expect("test never run", vs, "CODE-13", "src/BTests.cs", True)
        expect("deploy area flag without a subset", vs, "CODE-13", "data/deploy_areas.txt", True)
        expect("new game file in no area", vs, "CODE-13", "core/NoComment.cs", False)  # core/** covers it
        expect("new src file in no area", vs, "CODE-13", "src/Shim.cs", True)
        expect("literal 1/60 step", vs, "LOGIC-01", "core/Hud.cs", True)
        expect("HP outside ApplyHit (one suppressed)", vs, "LOGIC-04", "core/Hud.cs", True)
        expect("HP inside ApplyHit", vs, "LOGIC-04", "core/Combat.cs", False)
        expect("unseeded Random", vs, "LOGIC-05", "core/Hud.cs", True)
        expect("pattern inserted before others", vs, "LOGIC-07", "core/Bosses.cs", True)
        n_ui = [v for v in vs if v.rule == "CODE-05" and v.path == "src/QuestUi.cs"]
        n_slot = [v for v in vs if v.rule == "CODE-05" and v.path == "src/SlotBar.cs"]
        n_hp = [v for v in vs if v.rule == "LOGIC-04" and v.path == "core/Hud.cs"]
        n_shim = [v for v in vs if v.rule == "CODE-11" and v.path == "src/Shim.cs"]
        for what, got, want in (("UI colour: one literal, not the tok", n_ui, 1), ("slot face: Ult.Name only, not SlotSkill", n_slot, 1), ("HP: the std-ok line is skipped", n_hp, 1),
                                ("ns21: the #if !UNITY_SHIM line is skipped", n_shim, 1)):
            if len(got) != want:
                ok[0] = False; print("FAIL %s: %d (%s)" % (what, len(got), "; ".join(map(str, got))))
            else:
                print("pass %s" % what)

        # good fixes: append the pattern and the enum member, migrate, register; the changed-lines filter
        w("core/Enemies.cs", hdr + "enum EnemyKind { Grunt, Bat, Golem, Imp }\nsealed partial class World\n{\n}\n")
        w("core/Bosses.cs", hdr + "sealed partial class World\n{\n    static readonly Dictionary<EnemyKind, BossDef> D = new()\n    {\n"
          "        [EnemyKind.Golem] = new(1, new BossPat[]\n        {\n            new(\"smash\", Near: 1),\n            new(\"sweep\", Near: 1),\n            new(\"leap\", Near: 1),\n        }),\n    };\n}\n")
        w("core/Meta.cs", hdr + "static partial class Meta\n{\n    public const int ProfileVersion = 4;\n    static void L(P p) { if (p.Version < 3) M3(); if (p.Version < 4) M4(); }\n}\n")
        vs = run(base)
        expect("enum appended", vs, "CODE-10", "core/Enemies.cs", False)
        expect("profile version with migration", vs, "CODE-10", "core/Meta.cs", False)
        expect("pattern appended", vs, "LOGIC-07", "core/Bosses.cs", False)
        g("add", "-A"); g("commit", "-qm", "bad")
        w("core/Hud.cs", (open(os.path.join(tmp, "core/Hud.cs"), encoding="utf-8").read()) + "// one more line\n")
        vs = run("HEAD")
        expect("--base: an untouched old line is not re-reported", vs, "LOGIC-05", "core/Hud.cs", False)

        # baseline: the same violation matches by rule, path and message, whatever its line
        allv = check(Ctx(tmp))
        bl = os.path.join(tmp, "bl.txt")
        write_baseline(bl, allv, tmp)
        import io
        new, old = report(allv, load_baseline(bl), out=io.StringIO())
        if new or len(old) != len(allv):
            ok[0] = False; print("FAIL baseline: %d new after writing it" % len(new))
        else:
            print("pass baseline: %d violations written, all matched" % len(old))
        w("core/Hud.cs", "\n\n" + open(os.path.join(tmp, "core/Hud.cs"), encoding="utf-8").read())
        new, old = report(check(Ctx(tmp)), load_baseline(bl), out=io.StringIO())
        if new:
            ok[0] = False; print("FAIL baseline: moved lines reported as new: %s" % [str(v) for v in new])
        else:
            print("pass baseline: moved lines still match")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("check_%s selftest: %s" % (TOOL, "all passed" if ok[0] else "FAILED"))
    return 0 if ok[0] else 1


if __name__ == "__main__":
    sys.exit(main())
