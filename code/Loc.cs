namespace SlateBrawler;

// English UI text, keyed by the exact Korean source string; see docs/plans/2026-11-04-english.md.
// Templates keep their {0},{1}... holes in both languages. A missing key shows the Korean as it is,
// and tools/check_loc.py lists every Hangul literal in src that has no entry in data/loc/en.tsv.
static partial class Loc
{
    // The languages, in the settings row's order, each by its ISO 639-1 code and its own name (docs/plans/2026-11-22-onboard.md D1).
    // Korean is the source: its strings are the keys. Every other language reads its own table (Tables); a key missing there
    // shows the Korean. A new language is one row here, its table and its column in the lore pack (Lore.Name reads ko or en today).
    public static readonly (string Code, string Name)[] Languages = { ("ko", "한국어"), ("en", "English") };
    public const int Korean = 0, EnglishLang = 1;
    public static int Lang; // an index into Languages; saved as lang=<index> in settings.txt (0 Korean, 1 English, as before)
    public static bool English { get => Lang == EnglishLang; set => Lang = value ? EnglishLang : Korean; }
    public static string LangName => Languages[Lang].Name;

    // The first launch's language from the OS UI language's code (owner 11-22 brief: Korean -> ko, anything else -> en): a
    // language we have by its code, else English.
    public static int FromOs(string code)
    {
        int i = Array.FindIndex(Languages, l => string.Equals(l.Code, code, StringComparison.OrdinalIgnoreCase));
        return i >= 0 ? i : EnglishLang;
    }

    // The settings row's step: the next language round the list.
    public static void Step(int delta) => Lang = ((Lang + delta) % Languages.Length + Languages.Length) % Languages.Length;

    static Dictionary<string, string>[] Tables => tables ??= new[] { null, Dict }; // per language; Korean has none (the keys)
    static Dictionary<string, string>[] tables;

    public static string T(string ko) => Lore.Fill(Lang > 0 && Tables[Lang].TryGetValue(ko, out var tr) ? tr : ko); // {@id}: a name of the setting (Lore.cs)

    public static string F(string ko, params object[] args) => string.Format(T(ko), args);

    public static IReadOnlyDictionary<string, string> Entries => Dict; // for the selftests

    // text kept beside its data (data/journals.txt) joins the dictionary when loaded; a key already here wins
    internal static void Add(string ko, string en) => Dict.TryAdd(ko, en);

    // The common guard path (TreePaths.Daggers.cs) and the items keep their own text beside their data; it joins the dictionary
    // once. A key already here wins (tools/check_loc.py reports a repeat).
    // The items keep their own text beside their data; it joins the dictionary once. A key already here wins (tools/check_loc.py
    // reports a repeat).
    static Loc()
    {
        foreach (var extra in new[] { ItemText })
            foreach (var kv in extra) Dict.TryAdd(kv.Key, kv.Value);
    }

    // The English table lives in data/loc/en.tsv: <korean> TAB <english> [TAB <note>] a line, # notes and blank lines skipped,
    // \t \n \r \\ escapes in both texts. Read once, when Loc is first used; a missing file leaves the Korean showing.
    public static readonly List<string> Problems = new(); // "data/loc/en.tsv:<line>: ..." (the smoke's Load line reads it); before Dict: its reader fills it
    static readonly Dictionary<string, string> Dict = Read(Path.Combine(AppContext.BaseDirectory, "data", "loc", "en.tsv"));

    static Dictionary<string, string> Read(string path)
    {
        var d = new Dictionary<string, string>();
        if (!File.Exists(path)) { Problems.Add("data/loc/en.tsv missing"); return d; }
        var lines = File.ReadAllLines(path);
        for (int n = 0; n < lines.Length; n++)
        {
            string line = lines[n];
            if (line.Length == 0 || line[0] == '#') continue;
            var f = line.Split('\t');
            if (f.Length < 2 || f.Length > 3 || f[0].Length == 0) { Problems.Add($"data/loc/en.tsv:{n + 1}: not <korean> TAB <english> [TAB <note>]"); continue; }
            d[Unescape(f[0])] = Unescape(f[1]);
        }
        return d;
    }

    static string Unescape(string s)
    {
        if (s.IndexOf('\\') < 0) return s;
        var b = new System.Text.StringBuilder(s.Length);
        for (int i = 0; i < s.Length; i++)
        {
            char c = s[i];
            if (c == '\\' && i + 1 < s.Length)
            {
                char e = s[++i];
                if (e == 't') b.Append('\t');
                else if (e == 'n') b.Append('\n');
                else if (e == 'r') b.Append('\r');
                else if (e == '\\') b.Append('\\');
                else b.Append('\\').Append(e); // not an escape: kept as written
            }
            else b.Append(c);
        }
        return b.ToString();
    }
}
