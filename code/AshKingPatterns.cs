namespace SlateBrawler;

// 재의 왕 as the spellblade (마검사), the gatekeeper of floor 4 (docs/design/ashking-spellblade-proposal.md 2판, owner 2026-11-17
// "지금 스프라이트를 확정하고 패턴·이펙트 구현으로 넘어가기"; plan docs/plans/2026-11-17-ashking-impl.md). One rule keeps him apart from
// 천마: the sword cuts only where it reaches, everything that travels is fire magic (circles drawn on the floor, burning ash, the
// cape's embers); no sword qi flies. Body: the Sprite Forge set ashkingsb (data/boss_body.txt `use AshKing spellblade`).
// Frame (docs/design/boss-moveset.md): basic chop, punish grip, dash rush, right click verdict, patterns mantle / brand / sigil /
// ignite, the phase-2 gimmick 화구 덮기 (rally, Gatekeepers.cs), the ultimate 재의 대관식 (core/AshKingUlt.cs).
// Every number: its knobs row in data/boss_tempo.txt (the constants below are the fallbacks); the ultimate's data/boss_ult.txt.
sealed partial class World
{
    public const int AkChop = 0, AkGrip = 1, AkRush = 2, AkVerdict = 3, AkMantle = 4, AkBrand = 5, AkSigil = 6, AkIgnite = 7, AkRally = 8, AkUlt = 9;
    internal static readonly Color AkFire = new(255, 130, 50);
    public const string AkUltName = "{@ashking.ult}";
    // the cape's embers (5 잿불 망토, ult W3): hit radius, the sheet (16 turned frames, DrawProjectile)
    public const float AkEmberR = 4;
    public const string AkEmberArt = "gk_ak_ember_dir16";

    static BossDef AshKingGate() => new(new[] { 0.75f, 0.5f, 0.25f }, 50, 34, 0.65f, AkGrip, AkUlt, 4, new BossPat[]
    {
        new("chop", Near: 2.5f, Mid: 1.5f, Far: 0, Cd: 3),                   // 0 화염 내려베기 (일반: blade box + tip burst, 2 / 4 blows re-aimed)
        new("grip", Near: 0.6f, Mid: 0, Far: 0, Cd: 4),                      // 1 화염 손아귀 (근접 응징: a tracking hand, a real grab)
        new("rush", Near: 0.3f, Mid: 2, Far: 3, Cd: 6, Closer: true),        // 2 화맥 질주 (돌진: past the duck, V waves off its path)
        new("verdict", Near: 2.5f, Mid: 2, Far: 0.3f, Cd: 7, Big: true),     // 3 왕의 판결 (우클릭: a plate levered up, flipped over its hinge)
        new("mantle", Near: 1, Mid: 2.5f, Far: 2.5f, Cd: 7),                 // 4 잿불 망토 (bullet hell: four layers of embers, shifting gaps)
        new("brand", Min: 2, Near: 1, Mid: 1.5f, Far: 1.5f, Cd: 12),         // 5 불의 낙인 (30 s on the duck; the seal trench dispels it)
        new("sigil", Min: 2, Near: 1, Mid: 2, Far: 2, Cd: 6),                // 6 염화진 (circles drawn ahead of her, burst at once)
        new("ignite", Min: 3, Near: 1, Mid: 1.5f, Far: 1.5f, Cd: 12, Big: true), // 7 재의 점화 (ash heaps catch from the sword; opens phase 3)
        new("rally", Min: 2, Near: 0, Mid: 0, Far: 0, Scripted: true),       // 8 S2 화구 덮기 (Gatekeepers.cs AshKingGimmick*)
        new("ult", Min: 4, Near: 0, Mid: 0, Far: 0, Big: true),              // 9 재의 대관식 (궁극기)
    }, new[] { (4, 2, false), (0, 3, false), (6, 0, false), (5, 0, false) }, Opens: new[] { AkRally, AkIgnite, AkUlt }, Turn: 0.25f, Back: 0.2f);
    // (its chains, proposal 3절: mantle -> rush (it runs at where she wove to), chop -> verdict (the floor under her sidestep),
    //  sigil -> chop (where she turned), brand -> chop (she keeps her roll))

    static float AkK(Enemy e, string anim, string key, float fb) => BossTempo.Knobs(e.Kind, anim) is { } k ? KnOf(k, key, fb) : fb;
    // the running pattern's knob (its row's waves / step / gap are the row's own fields, the rest its extra numbers)
    static float Kn(Enemy e, string key, float fb) => BossTempo.Knobs(e.Kind, e.Anim) is { } k ? KnOf(k, key, fb) : fb;
    static float KnOf(TempoSeries k, string key, float fb) => key switch { "waves" => k.Waves, "step" => k.Step, "gap" => k.Gap, _ => k.Get(key, fb) };
    static float AkRec(Enemy e, float fb) => Kn(e, "rec", fb);

    // ---------- the ash on the floor (fuel for 재의 점화; drawn as scorch) ----------
    // Spots his fire leaves (the chop's tip, the rush's path, a brand's burst, phase 4's falling ash): r, until (world time).
    internal readonly List<(Vector2 At, float R, float Until)> AkAsh = new();
    public const float AkAshLife = 20, AkAshMost = 24, AkAshFallEvery = 4;
    float akAshFallT;

    void AkAddAsh(Vector2 at, float r)
    {
        AkAsh.Add((at, r, Time + AkAshLife));
        while (AkAsh.Count > AkAshMost) AkAsh.RemoveAt(0);
    }

    // ---------- the dispatcher ----------

    void AshKing(Enemy e, int id)
    {
        int ph = e.BossPhase;
        var to = Norm(Player.Pos - e.Pos);
        if (to != Vector2.Zero) e.Aim = to;
        switch (id)
        {
            case AkChop: AkChopRun(e, ph); break;
            case AkGrip: AkGripRun(e, ph); break;
            case AkRush: AkRushRun(e, ph, AkK(e, "rush", "lead", 0.8f), (int)AkK(e, "rush", ph >= 4 ? "n4" : "n", ph >= 4 ? 4 : 2)); break;
            case AkVerdict: AkVerdictRun(e, ph); break;
            case AkMantle: AkMantleRun(e, ph); break;
            case AkBrand: AkBrandCast(e); break;
            case AkSigil: AkSigilRun(e, ph); break;
            case AkIgnite: AkIgniteRun(e, ph); break;
            case AkRally: AshKingGimmickStart(e); break; // 화구 덮기: the sword opens a great vent (Gatekeepers.cs)
            case AkUlt: AkUltRun(e); break;              // core/AshKingUlt.cs
        }
    }

    // A brand alive: no second one; none while the vent burns (the roll into it is the gimmick's); the sigil never on the trench.
    bool AshKingAllows(Enemy e, int id) => id != AkBrand || AkBrandOn == null && !(e.RelicOn && ventBurning);

    // ---------- 0 화염 내려베기 ----------
    // The greatsword brought down at the duck: a blade box `len` from its middle, `half` a side, and a burst r `tip` at its point;
    // n blows (2 to phase 2, `waves` from phase 3), each laid at where she is as it shows, the first `first` ahead, the next `lead`
    // ahead, `gap` apart. The tip leaves a small fire (an ember while the vent burns) and ash.
    void AkChopRun(Enemy e, int ph)
    {
        int n = ph >= 3 ? Math.Max(2, (int)Kn(e, "waves", 4)) : 2;
        float first = Kn(e, "first", 0.9f), lead = Kn(e, "lead", 0.5f), gap = Kn(e, "gap", 0.45f) * BeatOf(e);
        float len = Kn(e, "len", 96), half = Kn(e, "half", 12), tip = Kn(e, "tip", 22), dmg = Kn(e, "damage", 14), tipDmg = Kn(e, "tipdamage", 12);
        for (int k = 0; k < n; k++)
        {
            int kk = k;
            float land = first + k * gap, lay = k == 0 ? 0 : MathF.Max(0, land - lead);
            AtT(e, lay, () =>
            {
                var d = Norm(Player.Pos - e.Pos);
                if (d == Vector2.Zero) d = e.Aim;
                e.Aim = d;
                var hb = Rect(e, e.Pos, d, len, half, land - lay, dmg);
                hb.ActivateFx = "ak_chop"; hb.FxRot = Angle(d); hb.Knockback = 170; hb.Hitstop = 0.07f; hb.Color = AkFire; hb.Sound = "slash_heavy";
                var at = e.Pos + d * len;
                var t = Telegraph(e, at, tip, land - lay, tipDmg, "ak_chop_tip");
                t.Knockback = 150; t.Hitstop = 0.05f; t.Color = AkFire; t.Shake = kk == n - 1;
                Later(e, land - lay, () => { ThBurn(e, at - d * 8, d, 16, 8, ThBurnLife, true); AkAddAsh(at, 16); });
            });
        }
        float end = first + (n - 1) * gap;
        Act(e, first, MathF.Max(0.45f, end - first + 0.05f), AkRec(e, 0.4f));
    }

    // ---------- 1 화염 손아귀 (the grab) ----------
    // The empty left hand takes fire and seizes a hugging duck: a hand box `half` a side reaching `reach` past the body's edge
    // follows her round the body (`turn` deg/s, timeline) for `track` s, then holds `lock` s and closes. Caught, she is lifted
    // (`lift` px), burns `hold` s with no control, and is slammed down (`slam`). From phase 3 a second hand as the first closes
    // (tracking `track2` s).
    // Answer: round the body faster than the hand (a roll), or out of its reach.
    internal Enemy AkGrabBy; internal float AkGrabT; float akGrabLift, akGrabSlam;

    void AkGripRun(Enemy e, int ph)
    {
        float track = Kn(e, "track", 0.6f), lk = Kn(e, "lock", 0.35f), track2 = Kn(e, "track2", 0.3f);
        float land = track + lk, end = land;
        AkHand(e, track, lk);
        if (ph >= 3) // the second hand opens as the first closes (it lands track2 + lock later)
        {
            AtT(e, land, () => { if (AkGrabBy == null) AkHand(e, track2, lk); });
            end = land + track2 + lk;
        }
        Act(e, land, MathF.Max(Kn(e, "hold", 0.6f), end - land + 0.1f), AkRec(e, 0.5f)); // (a lone hand's hit pose held: BossMotionTests M3)
    }

    void AkHand(Enemy e, float track, float lk)
    {
        float half = Kn(e, "half", 18), reach = e.Radius + Kn(e, "reach", 44), turn = MathHelper.ToRadians(Kn(e, "turn", 140));
        akGrabLift = Kn(e, "lift", 10); akGrabSlam = Kn(e, "slam", 16);
        float hold = Kn(e, "hold", 0.6f);
        var d = Norm(Player.Pos - e.Pos);
        if (d == Vector2.Zero) d = e.Aim;
        var hb = Rect(e, e.Pos, d, reach, half, track + lk, Kn(e, "damage", 4));
        hb.ActivateFx = "ak_grip"; hb.Knockback = 0; hb.Hitstop = 0.05f; hb.Color = AkFire; hb.Life = 0.12f;
        bool caught = false; int guards = -1; // a guard or a parry of it (facing him) stops the grab: only a parry, never a counter
        hb.Step = (h, dt) =>
        {
            if (h.Delay > lk) // following her round the body
            {
                var want = Norm(Player.Pos - e.Pos);
                if (want == Vector2.Zero) return;
                float a = Angle(h.Dir), b = Angle(want), da = MathHelper.WrapAngle(b - a), most = turn * dt * MathF.Max(0.1f, e.Tempo);
                a += Math.Clamp(da, -most, most);
                h.Dir = FromAngle(a); h.Reach = h.Dir * reach; h.Pos = e.Pos;
                e.Aim = h.Dir;
                return;
            }
            if (h.Delay > 0 || caught) return;
            if (guards < 0) { guards = Blocks + Parries; return; } // (its first live frame: before it is tested on her)
            if (!h.LastHit.ContainsKey(Player)) return;
            caught = true;
            if (Blocks + Parries == guards) AkGrab(e, hold);
        };
    }

    void AkGrab(Enemy e, float hold)
    {
        AkGrabBy = e; AkGrabT = hold;
        Player.Vel = Vector2.Zero; Player.DashTime = 0;
        Events.Add("ashking grab");
        if (!MoveFxOff && BossFxOf("gk_ak_gripfire") != null) BossFx("gk_ak_gripfire", Player.Pos, follow: Player);
    }

    // Each frame: the duck in his hand, then the slam (none when the hold was cut by a groggy, a phase change or his fall).
    void AkGrabTick(float dt)
    {
        if (AkGrabBy is not { } e) return;
        bool cut = e.Dead || e.Groggy > 0 || e.PhaseT > 0 || Player.Dead;
        var side = new Vector2(e.FaceL ? -1 : 1, 0);
        Player.Pos = InArena(e.Pos + side * (e.Radius + 8), DuckRadius + 2);
        Player.Z = cut ? 0 : akGrabLift; Player.Vel = Vector2.Zero; Player.DashTime = 0;
        Player.Hitstun = MathF.Max(Player.Hitstun, 0.05f); Player.Invuln = MathF.Max(Player.Invuln, 0.05f);
        if (!cut && (AkGrabT -= dt) > 0) return;
        AkGrabBy = null; Player.Z = 0;
        if (cut) return;
        var slam = EnemyHit(e, akGrabSlam, 10);
        slam.Pos = Player.Pos; slam.Knockback = 200; slam.Hitstop = 0.1f; slam.Shake = true; slam.Unblockable = true; slam.Color = AkFire;
        Player.Invuln = 0;
        ApplyHit(slam, Player);
        if (!MoveFxOff && BossFxOf("gk_ak_gripslam") != null) BossFx("gk_ak_gripslam", Player.Pos);
        Shake = MathF.Max(Shake, 0.25f);
        Sfx("boss_slam");
    }

    // ---------- 2 화맥 질주 ----------
    // The burning greatsword dragged along the floor: a path locked as it shows (`lead` s), from the body through the duck's spot
    // to `over` px past her; it runs it at `speed` px/s (its body blow `half` a side). `wlag` s after the body passes a stretch, fire
    // waves spread out from the path (from `inner` to `wave` px off it, both sides, a strip every `seg` px): the path's middle is
    // already burnt. n runs, each next one laid from where it stopped (`relead` s).
    void AkRushRun(Enemy e, int ph, float lead, int left)
    {
        float over = Kn(e, "over", 40), half = Kn(e, "half", 10), speed = Kn(e, "speed", 520), least = Kn(e, "least", 140);
        var d0 = Norm(Player.Pos - e.Pos);
        if (d0 == Vector2.Zero) d0 = e.Aim;
        // through her spot to `over` past it, at least `least` long (from where he landed by her, the run carries on past her)
        float want = MathF.Max(Vector2.Distance(Player.Pos, e.Pos) + over, least);
        var end = InArena(e.Pos + d0 * want, e.Radius + WallMargin);
        if (Vector2.Distance(end, e.Pos) < 24) end = InArena(e.Pos - d0 * least, e.Radius + WallMargin); // (pinned at a wall: back off instead)
        e.Aim = Norm(end - e.Pos);
        var lane = Rect(e, e.Pos, end - e.Pos, Vector2.Distance(end, e.Pos), half, lead, 0);
        lane.Ghost = true; lane.Art = "lane"; lane.Life = 0;
        lane.Step = (h, _) => { var to = end - e.Pos; if (to.LengthSquared() > 1) { h.Pos = e.Pos; h.Dir = Norm(to); h.Reach = to; } }; // (the end locked; from the body)
        // the run: the path's own blows, told from the start: its `blocks` stretches each go off as the body crosses them (the
        // body a ghost: its path bites), and fire waves either side (`inner`-`wave` px off it) `wlag` s after it leaves each
        // stretch; the path's middle stays burnt and bare. The start stays where the path was laid (a shove in the wind-up is undone).
        var from = e.Pos; var d = e.Aim; float len = Vector2.Distance(end, e.Pos);
        float seg = Kn(e, "seg", 16), inner = Kn(e, "inner", 40), wave = Kn(e, "wave", 150), wlag = Kn(e, "wlag", 0.3f), wdmg = Kn(e, "wdamage", 12);
        float tempo = MathF.Max(0.1f, e.Tempo), dmg = Kn(e, "damage", 16);
        int blocks = Math.Max(1, (int)Kn(e, "blocks", 2)), segs = Math.Max(blocks, (int)(len / seg));
        var across = new Vector2(-d.Y, d.X);
        for (int bk = 0; bk < blocks; bk++)
        {
            int i0 = bk * segs / blocks, i1 = (bk + 1) * segs / blocks;
            float u0 = i0 * len / segs, u1 = i1 * len / segs;
            float cross = lead + (u0 + u1) / 2 / speed * tempo, leave = lead + u1 / speed * tempo;
            var path = Rect(e, from + d * u0, d, u1 - u0, half, cross, dmg);
            path.ActivateFx = "ak_drag"; path.FxRot = Angle(d); path.Knockback = 200; path.Hitstop = 0.06f; path.Color = AkFire;
            if (bk == 0) path.Sound = "slash_heavy";
            for (int i = i0; i < i1; i++)
            {
                var mid = from + d * ((i + 0.5f) * len / segs);
                foreach (int sg in new[] { -1, 1 })
                {
                    var o = mid + across * (sg * inner);
                    float l = MathF.Min(wave - inner, BeamLength(o, across * sg));
                    if (l < 6) continue;
                    var w = Rect(e, o, across * sg, l, len / segs / 2 + 0.5f, leave + wlag, wdmg);
                    w.ActivateFx = "ak_rushwave"; w.FxRot = Angle(across * sg); w.Knockback = 150; w.Hitstop = 0.03f; w.Color = AkFire;
                    if (bk == 0 && i == i0 && sg == 1) w.Sound = "explode";
                }
            }
        }
        // from phase 3 the dragged fire flares back up along the path (`flare` a side) as the waves go off, `flead` s later:
        // the burnt middle that saved her from the waves is no place to stand on (out again, into the floor the waves just left)
        float flare = Kn(e, "flare", 44), flead = Kn(e, "flead", 0.62f), wavesOff = lead + len / speed * tempo + wlag;
        if (ph >= 3 && flare > 0)
            AtT(e, wavesOff, () =>
            {
                var f = Rect(e, from, d, len, flare, flead, Kn(e, "flaredamage", 14));
                f.ActivateFx = "ak_flare"; f.FxRot = Angle(d); f.Knockback = 160; f.Hitstop = 0.05f; f.Color = AkFire; f.Sound = "explode";
            });
        Later(e, lead, () =>
        {
            e.Pos = from;
            Sfx("dash");
            Charge(e, end, speed, 0, half, 0, () =>
            {
                for (int k = 0; k * 24 < len; k++) AkAddAsh(from + d * MathF.Min(len, k * 24 + 12), 12);
                ThBurn(e, from, d, len, 4, 0.01f, true); // (no fire on the burnt path; while the vent burns its ember core stays)
                if (left > 1) { float rl = Kn(e, "relead", 0.6f); Act(e, rl, 9, AkRec(e, 0.5f)); AkRushRun(e, ph, rl, left - 1); }
            });
            if (Hitboxes.Count > 0 && Hitboxes[^1] is { Attached: true } body && body.Owner == e) body.Ghost = true; // (its path bites)
        });
        Act(e, lead, 9, AkRec(e, 0.5f)); // (the run ends the strike: Charge's done)
    }

    // ---------- 3 왕의 판결 ----------
    // The sword raised (the crown flares), then driven into the floor under the duck: the plate (`w` across x `dp` deep, centred on
    // her) levers up (`lift` damage) after `rear` s, its far edge the glowing hinge; `flip` s later it falls over the hinge onto the
    // cell beyond (`fall`). From phase 3 a second pair `again` s later under where she is then.
    void AkVerdictRun(Enemy e, int ph)
    {
        float rear = Kn(e, "rear", 1.3f), flip = Kn(e, "flip", 0.5f), again = Kn(e, "again", 0.6f);
        int n = ph >= 3 ? 2 : 1;
        for (int k = 0; k < n; k++)
        {
            float land = rear + k * (flip + again), lay = k == 0 ? 0 : land - Kn(e, "lead", 0.7f);
            int kk = k;
            // the second plate under her again, turned square to the first (its hinge to a side): the floor she stepped back onto
            // levers up the other way
            AtT(e, lay, () => AkPlate(e, Player.Pos, land - lay, flip, Kn(e, "w", 176), Kn(e, "dp", 112), Kn(e, "lift", 18), Kn(e, "fall", 26), "ak_plate", Kn(e, "inset", 28), kk == 0 ? 0 : 90));
        }
        Later(e, rear, () => e.Stuck = Kn(e, "stuck", 0.6f));
        float end = rear + (n - 1) * (flip + again) + flip;
        Act(e, rear, end - rear + 0.05f, AkRec(e, 0.4f));
    }

    // One plate under `at` (its axis from the body), lifting `delay` ahead, flipping `flip` later (also the ultimate's W6).
    // The plate is laid with her `inset` px past its near edge (the body side): the way out is back toward him or aside; its far
    // edge is the hinge and the cell beyond it (shown with the plate) is where it falls.
    void AkPlate(Enemy e, Vector2 at, float delay, float flip, float w, float dp, float lift, float fall, string fx, float inset, float turn = 0)
    {
        var u = Norm(at - e.Pos);
        if (u == Vector2.Zero) u = e.Aim;
        e.Aim = u;
        if (turn != 0) u = Rot(u, Rng.Next(2) == 0 ? turn : -turn);
        var from = at - u * MathF.Min(inset, dp / 2);
        var hb = Rect(e, from, u, dp, w / 2, delay, lift);
        hb.ActivateFx = fx; hb.FxRot = Angle(u); hb.Knockback = 180; hb.Hitstop = 0.08f; hb.Shake = true; hb.Color = AkFire; hb.Sound = BossSnd(e.Kind, 1);
        var f = Rect(e, from + u * dp, u, dp, w / 2, delay + flip, fall);
        f.ActivateFx = fx + "_flip"; f.FxRot = Angle(u); f.Knockback = 240; f.Hitstop = 0.1f; f.Shake = true; f.Color = AkFire; f.Sound = "explode";
    }

    // ---------- 4 잿불 망토 (bullet hell) ----------
    // The cape swung (`swing` s), then `layers` layers of embers `gap` s apart, each a fan round the duck's side (`fan` deg; phase 3
    // `fan3`, phase 4 `fan4`), embers `step` deg apart and one left out (the empty slot). Each layer turns `spiral` deg one way (the
    // way flips each cast) and its empty slot moves one step toward where the duck is heading (a coin when she stands). They fly
    // `speed` px/s (`speed4` in phase 4, x the tempo) from the body's edge to the walls. Each layer's embers gather at the cape's
    // tip `cue` s before it flies. Phase 4: a second set `second` s after the first starts, turning the other way.
    int akSpiralWay = 1;

    void AkMantleRun(Enemy e, int ph)
    {
        float swing = Kn(e, "swing", 0.6f), gap = Kn(e, "gap", 0.45f) * BeatOf(e), cue = Kn(e, "cue", 0.3f);
        int layers = Math.Max(1, (int)Kn(e, "layers", 4));
        float fan = ph >= 4 ? Kn(e, "fan4", 200) : ph >= 3 ? Kn(e, "fan3", 160) : Kn(e, "fan", 120);
        float step = Kn(e, "step", 12), spiral = Kn(e, "spiral", 6);
        float speed = (ph >= 4 ? Kn(e, "speed4", 80) : Kn(e, "speed", 70)) * MathF.Max(0.1f, e.Tempo);
        float dmg = Kn(e, "damage", 8);
        int sets = ph >= 4 ? 2 : 1;
        akSpiralWay = -akSpiralWay;
        float last = 0;
        for (int s = 0; s < sets; s++)
        {
            int way = s == 0 ? akSpiralWay : -akSpiralWay;
            float t0 = MathF.Max(swing, Kn(e, "first", 0.9f)) + s * Kn(e, "second", 1.2f);
            AkEmberLayers(e, t0, layers, gap, cue, fan, step, spiral * way, 1, speed, dmg, false, "ak_cue", 0, Kn(e, "first", 0.9f), Kn(e, "blead", 0.62f));
            last = t0 + (layers - 1) * gap;
        }
        float go = MathF.Max(swing, Kn(e, "first", 0.9f));
        Later(e, go, () => Sfx("swing"));
        Act(e, go, last - go + 0.1f, AkRec(e, 0.5f));
    }

    // The layers of one bullet-hell volley (the mantle's fan, the ult's ring: fan 360 with `holes` empty slots spread round it).
    // The fan's middle: toward the duck as the first layer flies; slots move toward where she is heading, one step a layer.
    // Each layer's embers are laid `blead` s before they fly (the first `first` s: from t0 - first), gathering at the body's edge
    // (told, like any mark); `cue` s before they fly the cape's (or the crown's) cue FX.
    void AkEmberLayers(Enemy e, float t0, int layers, float gap, float cue, float fan, float step, float spiral, int holes, float speed, float dmg, bool unblock, string cueFx, float holeTurn = 0, float first = 0, float blead = 0, float reach = 0)
    {
        int n = Math.Max(1, (int)MathF.Round(fan >= 359 ? 360 / step : fan / step + 1));
        float a0 = 0; int slot = 0, slotWay = 1;
        for (int L = 0; L < layers; L++)
        {
            int LL = L;
            float fly = t0 + L * gap;
            if (cueFx != null) AtT(e, MathF.Max(0, fly - cue), () => AkCue(e, cueFx));
            float lay = MathF.Max(0, fly - (L == 0 ? first : blead));
            AtT(e, lay, () =>
            {
                if (LL == 0)
                {
                    var to = Norm(Player.Pos - e.Pos);
                    a0 = MathHelper.ToDegrees(Angle(to == Vector2.Zero ? e.Aim : to));
                    // the empty slot starts on the duck's line (the knower steps into it); it then moves the way she goes
                    slot = fan >= 359 ? 0 : (n - 1) / 2;
                    var mv = PlayerMove;
                    float cross = to.X * mv.Y - to.Y * mv.X;
                    slotWay = MathF.Abs(cross) > 5 ? MathF.Sign(cross) > 0 ? 1 : -1 : Rng.Next(2) == 0 ? 1 : -1;
                }
                else if (holeTurn == 0)
                {
                    var to = Norm(Player.Pos - e.Pos);
                    var mv = PlayerMove;
                    float cross = to.X * mv.Y - to.Y * mv.X;
                    if (MathF.Abs(cross) > 5) slotWay = cross > 0 ? 1 : -1;
                    slot = Math.Clamp(slot + slotWay, 1, n - 2);
                }
                float baseDeg = a0 + LL * spiral;
                ulong skip = 0;
                if (fan >= 359)
                    for (int h = 0; h < holes; h++)
                    {
                        float hd = h * 360f / holes + (h % 2 == 0 ? 1 : -1) * LL * holeTurn; // the slots turn apart and back (ult W3)
                        int idx = ((int)MathF.Round(hd / step) % n + n) % n;
                        skip |= 1UL << idx;
                    }
                else skip = 1UL << slot;
                AkLayer(e, baseDeg, n, step, fan >= 359, skip, speed, dmg, unblock, fly - lay, reach);
                if (LL == 0) Sfx("ak_ember_cast"); // the embers flung (was the duck's bomb toss)
            });
        }
    }

    // One layer: n embers round `mid` deg (`ring`: from mid, all round), `skip` bits left out.
    void AkLayer(Enemy e, float mid, int n, float step, bool ring, ulong skip, float speed, float dmg, bool unblock, float delay = 0, float reach = 0)
    {
        float from = e.Radius + 2;
        for (int k = 0; k < n; k++)
        {
            if ((skip >> k & 1) != 0) continue;
            float a = MathHelper.ToRadians(ring ? mid + k * step : mid + (k - (n - 1) / 2f) * step);
            var d = new Vector2(MathF.Cos(a), MathF.Sin(a));
            var hb = EnemyHit(e, dmg, AkEmberR);
            hb.Projectile = true; hb.Pos = e.Pos + d * from; hb.Vel = d * speed;
            hb.Life = (reach > 0 ? MathF.Min(reach, BeamLength(hb.Pos, d) + 8) : BeamLength(hb.Pos, d) + 8) / MathF.Max(1, speed); // (reach: it burns out that far off)
            hb.Art = AkEmberArt; hb.Knockback = 60; hb.Hitstun = 0.2f; hb.Hitstop = 0.02f; hb.Color = AkFire; hb.Unblockable = unblock;
            hb.Delay = hb.Telegraph = delay; // (gathered at the edge till it flies; its own sheet is the mark)
            Hitboxes.Add(hb);
        }
    }

    // the embers gathering at the cape's tip before a layer flies (presentation)
    void AkCue(Enemy e, string what)
    {
        if (MoveFxOff) return;
        string sheet = what == "ak_cue" ? "gk_ak_capecue" : "gk_ak_crowncue";
        if (BossFxOf(sheet) == null) return;
        var at = what == "ak_cue" ? BossAnchors.At(e, "cape_tip") : BossAnchors.At(e, "crown");
        BossFx(sheet, at);
    }

    // ---------- 5 불의 낙인 (30 s) and the seal trench ----------
    internal sealed class AkBrandRun
    {
        public Enemy By; public Vector2 At; public float Age, Life; public int Pulses; public Hitbox Fuse;
        public Vector2? Trench; public Vector2 Along; public float Len, Half, Progress, Anchor = float.NaN; public bool Was;
    }
    internal AkBrandRun AkBrandOn;
    static float BrK(Enemy e, string key, float fb) => AkK(e, "brand", key, fb);

    void AkBrandCast(Enemy e)
    {
        float wind = BrK(e, "cast", 0.6f);
        Later(e, wind, () =>
        {
            AkBrandOn = new AkBrandRun { By = e, At = Player.Pos, Life = BrK(e, "life", 30) };
            Events.Add("ashking brand");
            Sfx(BossSnd(e.Kind, 2));
        });
        Act(e, wind, 0.3f, AkRec(e, 0.5f));
    }

    // Each frame of his fight: the brand on the duck and its pulses, the trench, the ash in phase 4, the grab.
    void AshKingTick(Enemy e, float dt)
    {
        AkGrabTick(dt);
        AkAsh.RemoveAll(a => a.Until < Time);
        if (e.BossPhase >= 4 && !e.Dead && (akAshFallT -= dt) <= 0) // phase 4: ash keeps falling (no harm; 재의 점화 burns it)
        {
            akAshFallT = AkAshFallEvery;
            for (int k = 0; k < 2; k++) AkAddAsh(InArena(new Vector2(Bounds.Left + Rng.NextSingle() * Bounds.Width, Bounds.Top + Rng.NextSingle() * Bounds.Height), 30), 18 + Rng.NextSingle() * 10);
        }
        if (AkBrandOn is not { } b) return;
        if (b.By != e) return;
        if (e.Dead) { AkBrandEnd(e, false); return; } // (not on her fall: the probes' statue duck has none)
        b.Age += dt;
        b.At = Player.Pos;
        if (b.Age >= b.Life) { AkBrandEnd(e, false); return; }
        // the trench `device` s after it was set (one pulse first), then the walk along it
        if (b.Trench == null && b.Age >= BrK(e, "device", 4)) AkTrenchOpen(e, b);
        if (b.Trench is Vector2 c && AkTrenchWalk(e, b, c, dt)) { AkBrandEnd(e, true); return; }
        // the pulses: the danger mark under her runs from one burst to the next (`first` s, then `every` s; its fuse ring closes
        // over the last `fuse` s: data/boss_fx.txt). A burst that would land within `quiet` s of one of his big blows, or while an
        // ember layer is within `near` px of her, waits a beat (`every` more): one roll asked of her at a time.
        float tempo = MathF.Max(0.1f, e.Tempo);
        if (b.Fuse != null && b.Fuse.Delay <= 0) // it went off: its spot burns; the next fuse at once
        {
            var f = Field(e, Telegraph(e, b.Fuse.Pos, b.Fuse.Radius, 0.01f, ThBurnDamage), BrK(e, "burn", 1.5f), ThBurnTick, AkFire);
            f.ActivateFx = "ak_brandburn"; f.Move = "brand";
            AkAddAsh(b.Fuse.Pos, b.Fuse.Radius * 0.6f);
            b.Fuse = null;
        }
        if (b.Fuse is { Gone: true }) b.Fuse = null; // (a groggy or a phase change cleared it: laid again)
        if (b.Fuse == null)
        {
            if (e.Groggy <= 0 && e.PhaseT <= 0) b.Fuse = AkPulse(e, b, b.Pulses++ == 0 ? BrK(e, "first", 1.6f) : BrK(e, "every", 3.0f));
        }
        else
        {
            float left = b.Fuse.Delay / tempo, near = BrK(e, "near", 60);
            bool shots = left < 0.3f && Hitboxes.Any(h => h.Owner == e && h.Projectile && !h.Gone && Vector2.DistanceSquared(h.Pos, Player.Pos) < near * near);
            if (AkBigLands(e, left) || shots) b.Fuse.Delay += BrK(e, "every", 3.0f) * tempo;
        }
    }

    // one of his big blows (a Big pattern's) lands within `quiet` s of `inS` real s from now
    bool AkBigLands(Enemy e, float inS)
    {
        float quiet = BrK(e, "quiet", 0.8f);
        var d = BossDefOf(e.Kind);
        foreach (var h in Hitboxes)
            if (h.Owner == e && !h.Gone && !h.Projectile && h.Delay > 0 && h.Damage > 0 && !h.Ghost && h.Art != "ak_fuse"
                && MathF.Abs(h.Delay / MathF.Max(0.1f, e.Tempo) - inS) < quiet && Array.Exists(d.Pats, p => p.Big && p.Anim == h.Move)) return true;
        return false;
    }

    // One pulse's mark under her: it follows her till `hold` s before it bursts (r `r`, `damage`, no guard; a roll's i-frames).
    Hitbox AkPulse(Enemy e, AkBrandRun b, float secs)
    {
        float r = BrK(e, "r", 30), hold = BrK(e, "hold", 0.1f), tempo = MathF.Max(0.1f, e.Tempo);
        var hb = Telegraph(e, Player.Pos, r, secs * tempo, BrK(e, "damage", 6), "ak_brandburst");
        hb.Unblockable = true; hb.RollThrough = true; hb.Knockback = 120; hb.Hitstop = 0.05f; hb.Color = AkFire; hb.Move = "brand";
        hb.Art = "ak_fuse";
        hb.Step = (h, _) => { if (h.Delay > hold * tempo && AkBrandOn == b) h.Pos = Player.Pos; };
        return hb;
    }

    void AkBrandEnd(Enemy e, bool dispelled)
    {
        var b = AkBrandOn;
        AkBrandOn = null;
        foreach (var h in Hitboxes) if (h.Owner == e && h.Art == "ak_fuse") h.Gone = true;
        if (b == null) return;
        var d = BossDefOf(e.Kind);
        if (e.PatCd.Length == d.Pats.Length) e.PatCd[AkBrand] = MathF.Max(e.PatCd[AkBrand], BrK(e, "again", 25));
        if (!MoveFxOff && BossFxOf(dispelled ? "gk_ak_branddispel" : "gk_ak_brandfade") != null) BossFx(dispelled ? "gk_ak_branddispel" : "gk_ak_brandfade", Player.Pos, under: true);
        if (b.Trench is Vector2 c && !MoveFxOff && BossFxOf("gk_ak_trenchbreak") != null) BossFx("gk_ak_trenchbreak", c, under: true);
        Events.Add(dispelled ? "ashking brand dispelled" : "ashking brand faded");
        if (dispelled) Sfx("vent_snuff");
    }

    // The ultimate starts: no brand in it.
    internal void AkBrandClear(Enemy e) { if (AkBrandOn != null) AkBrandEnd(e, false); }

    // Where the trench opens: `near`-`far` px from the duck, `wall` px off the walls, `king` px off his body, off the line from him
    // to her, clear of the props; a straight line `len` long, `half` a side, lying across the line from her to it.
    void AkTrenchOpen(Enemy e, AkBrandRun b)
    {
        float lo = BrK(e, "dnear", 90), hi = BrK(e, "dfar", 150), wall = BrK(e, "wall", 70), king = BrK(e, "king", 50), len = BrK(e, "len", 112);
        var line = Norm(e.Pos - Player.Pos);
        Vector2 best = Vector2.Zero; float top = float.MinValue;
        for (int i = 0; i < 24; i++)
        {
            float a = i * MathHelper.TwoPi / 24, r = lo + (hi - lo) * ((i * 7) % 5) / 4f;
            var dir = FromAngle(a);
            var at = Player.Pos + dir * r;
            float score = 0;
            if (!InsideArena(at, wall)) score -= 1000;
            if (Vector2.Distance(at, e.Pos) < e.Radius + king + len / 2) score -= 500;
            if (line != Vector2.Zero && Vector2.Dot(dir, line) > 0.8f) score -= 400;
            if (Obstacles.Any(o => Vector2.Distance(o.Pos, at) < o.Radius + PropClear + len / 2)) score -= 300;
            score -= MathF.Abs(r - (lo + hi) / 2) * 0.5f;
            if (score > top) { top = score; best = at; }
        }
        best = GateSpot(best, wall);
        var to = Norm(best - Player.Pos);
        b.Trench = best; b.Len = len; b.Half = BrK(e, "half", 10);
        b.Along = MathF.Abs(to.X) >= MathF.Abs(to.Y) ? Vector2.UnitY : Vector2.UnitX; // across her way to it: she walks to an end
        Events.Add("ashking trench");
        if (!MoveFxOff && BossFxOf("gk_ak_trenchopen") != null) BossFx("gk_ak_trenchopen", best, rot: b.Along.Y != 0 ? MathHelper.PiOver2 : 0, under: true);
    }

    // The walk: in at an end (within `entry` px of it), along it without leaving it to the other end; a roll along it counts.
    // Out of it the progress drains over `drain` s. Returns true when it is walked end to end.
    bool AkTrenchWalk(Enemy e, AkBrandRun b, Vector2 c, float dt)
    {
        var rel = Player.Pos - c;
        float along = Vector2.Dot(rel, b.Along), side = MathF.Abs(b.Along.X * rel.Y - b.Along.Y * rel.X);
        bool inside = MathF.Abs(along) <= b.Len / 2 + 2 && side <= b.Half + BrK(e, "slack", 4);
        float entry = BrK(e, "entry", 20), run = b.Len - 2 * BrK(e, "endpad", 6);
        if (inside)
        {
            if (!b.Was && (float.IsNaN(b.Anchor) || b.Progress <= 0) && b.Len / 2 - MathF.Abs(along) <= entry)
                b.Anchor = MathF.Sign(along) * b.Len / 2;
            if (!float.IsNaN(b.Anchor)) b.Progress = MathF.Max(b.Progress, MathF.Abs(along - b.Anchor) / MathF.Max(1, run));
        }
        else if (b.Progress > 0) b.Progress = MathF.Max(0, b.Progress - dt / BrK(e, "drain", 0.6f));
        if (!inside && b.Progress <= 0) b.Anchor = float.NaN;
        b.Was = inside;
        return b.Progress >= 1;
    }

    // ---------- 6 염화진 ----------
    // The left hand draws circles r `r` on the floor in turn (`gap` s apart): on the duck and ahead where she is heading (a side
    // when she stands), `step` px apart; then the sword is driven in (`plunge` s after the last) and all burst at once. 2 circles
    // in phases 2-3, 4 in phase 4. The trench is never drawn on. Answer: turn back or break off her line.
    void AkSigilRun(Enemy e, int ph)
    {
        int n = ph >= 4 ? (int)Kn(e, "n4", 5) : (int)Kn(e, "n", 2);
        float r = Kn(e, "r", 32), gap = Kn(e, "gap", 0.18f), plunge = Kn(e, "plunge", 0.6f), step = Kn(e, "step", 64), dmg = Kn(e, "damage", 18);
        float burst = (n - 1) * gap + plunge;
        var start = Player.Pos;
        var head = AkWalking() ? Norm(PlayerMove) : AkSide(e);
        // where they go round a duck that stands: along a side line first (ahead and behind her by turns), then out away from his
        // body, each on the floor whole and clear of the ones before (a step `step` apart)
        var stand = new List<Vector2>();
        {
            var away = Norm(start - e.Pos); if (away == Vector2.Zero) away = -head;
            var chosen = new List<Vector2> { InArena(start, r) };
            foreach (var (a, b2) in new[] { (1f, 0f), (-1f, 0f), (2f, 0f), (-2f, 0f), (1f, 1f), (-1f, 1f), (0f, 1f), (2f, 1f), (-2f, 1f), (0f, 2f) })
            {
                var q = start + head * (a * step) + away * (b2 * step);
                if (!InsideArena(q, r - 8) || chosen.Any(c => Vector2.Distance(c, q) < step * 0.9f) || Vector2.Distance(q, e.Pos) < e.Radius + r) continue;
                chosen.Add(q); stand.Add(InArena(q, r));
                if (stand.Count >= n - 1) break;
            }
            while (stand.Count < Math.Max(1, n - 1)) stand.Add(InArena(start + head * step * (stand.Count + 1), r));
        }
        for (int k = 0; k < n; k++)
        {
            int kk = k;
            AtT(e, k * gap, () =>
            {
                // the first on her; each next one `step` further along her way (where she is heading as it is drawn); when she
                // stands, ahead and behind her by turns along a side line
                var now = PlayerMove;
                bool walking = AkWalking();
                if (walking) head = Norm(now);
                var at = kk == 0 ? InArena(start, r) : walking ? InArena(Player.Pos + head * step * kk, r) : stand[Math.Min(kk - 1, stand.Count - 1)];
                if (AkBrandOn?.Trench is Vector2 c && Vector2.Distance(at, c) < AkBrandOn.Len / 2 + r) return; // never on the trench
                var hb = Telegraph(e, at, r, burst - kk * gap, dmg, "ak_sigil");
                hb.Knockback = 180; hb.Hitstop = 0.06f; hb.Color = AkFire; hb.Shake = kk == 0; hb.Sound = kk == 0 ? BossSnd(e.Kind, 1) : null;
                // the fire thread the sword sends to it as it is driven in (from his body's edge to the circle's)
                float thread = Kn(e, "thread", 14);
                var to = at - e.Pos; float tl = to.Length() - e.Radius - r;
                if (thread > 0 && tl > 8)
                {
                    var td = to / to.Length();
                    var th = Rect(e, e.Pos + td * e.Radius, td, tl, thread, burst - kk * gap, Kn(e, "threaddamage", 12));
                    th.ActivateFx = "ak_thread"; th.FxRot = Angle(td); th.Knockback = 120; th.Hitstop = 0.03f; th.Color = AkFire;
                }
            });
        }
        float end = burst;
        if (ph >= 3) // the sword pulled free: one more circle where she stands then, bursting `echo` s after the rest
        {
            float echo = Kn(e, "echo", 0.6f), elead = Kn(e, "elead", 0.5f);
            // (the strike holds through it: see Act below)
            AtT(e, burst + echo - elead, () =>
            {
                var hb = Telegraph(e, InArena(Player.Pos, r), r, elead, dmg, "ak_sigil");
                hb.Knockback = 180; hb.Hitstop = 0.06f; hb.Color = AkFire;
            });
            end = burst + echo;
        }
        Act(e, burst, MathF.Max(Kn(e, ph >= 4 ? "hold4" : "hold", 0.6f), end - burst + 0.15f), AkRec(e, 0.5f)); // (its hit pose held: BossMotionTests M3)
    }

    // she is on the move (walking or rolling; a jump of her spot, a probe's or a portal's, is no walk)
    bool AkWalking() => PlayerMove.LengthSquared() is > 100 and < 300 * 300;

    // a side square to the line from his body to the duck (a coin)
    Vector2 AkSide(Enemy e)
    {
        var d = Norm(Player.Pos - e.Pos);
        if (d == Vector2.Zero) d = Vector2.UnitX;
        return new Vector2(-d.Y, d.X) * (Rng.Next(2) == 0 ? 1 : -1);
    }

    // ---------- 7 재의 점화 ----------
    // Ash falls in heaps: on a jittered grid of `cell` px about `share` of the floor (her cell always) r `rmin`-`rmax`, and every
    // ash spot his fire left (AkAsh) is fuel too. `fall` s later fire runs out from the planted sword along the fuel at `speed`
    // px/s: each heap bursts as the front reaches it. Phase 4: `again` s after the last heap the bare floor's ash burns too (the
    // whole floor but the heaps just burnt: burnt ash does not burn again). The trench gets no ash.
    internal readonly List<(Vector2 At, float R)> AkHeaps = new(); // the last ignite's heaps (selftest)

    void AkIgniteRun(Enemy e, int ph)
    {
        if (ph == 3) e.GatePending = false;
        float fall = Kn(e, "fall", 1.0f), dmg = Kn(e, "damage", 18);
        var heaps = AkFuel(e, Kn(e, "cell", 116), Kn(e, "share", 0.55f), Kn(e, "rmin", 40), Kn(e, "rmax", 56), true);
        AkHeaps.Clear(); AkHeaps.AddRange(heaps);
        foreach (var a in AkAsh) heaps.Add((a.At, a.R + 6));
        AkAsh.Clear();
        float lastAt = fall;
        bool loud = true;
        float ring = Kn(e, "ring", 180), rbeat = Kn(e, "rbeat", 0.25f);
        foreach (var (at, r) in heaps)
        {
            // the fire runs out from the sword: the heaps burn in rings (`ring` px of fuel a ring, `rbeat` s apart, three at most)
            float t = fall + Math.Min(2, (int)(MathF.Max(0, Vector2.Distance(at, e.Pos) - e.Radius - r) / ring)) * rbeat;
            lastAt = MathF.Max(lastAt, t);
            var hb = Telegraph(e, at, r, t, dmg, "ak_heap");
            hb.Knockback = 160; hb.Hitstop = 0.04f; hb.Color = AkFire; hb.Art = "ak_ashheap";
            if (loud) { hb.Sound = BossSnd(e.Kind, 1); hb.Shake = true; loud = false; }
        }
        float end = MathF.Max(lastAt, fall + Kn(e, "hold", 0.75f) - 0.1f); // (its hit pose held: BossMotionTests M3)
        if (ph >= 4)
        {
            float again = Kn(e, "again", 0.8f), lead = Kn(e, "lead", 0.8f);
            var start = Player.Pos; // her heap gets fresh ash: the way is to another burnt heap
            AtT(e, MathF.Max(0, lastAt + again - lead), () => AkBareBurn(e, AkHeaps.Where(h => Vector2.Distance(h.At, start) > h.R).ToList(), lead, dmg, "ak_bare"));
            end = lastAt + again;
        }
        Act(e, fall, end - fall + 0.1f, AkRec(e, 0.6f));
    }

    // The bare floor burning: one box over the whole floor, the burnt heaps cut out (r of the least heap, less a little).
    Hitbox AkBareBurn(Enemy e, List<(Vector2 At, float R)> burnt, float lead, float dmg, string fx)
    {
        var A = Bounds;
        var hb = Rect(e, new Vector2(A.Left, A.Center.Y), Vector2.UnitX, A.Width, A.Height / 2f + 1, lead, dmg);
        hb.Holes = burnt.Select(h => h.At).ToList();
        hb.HoleR = burnt.Count > 0 ? burnt.Min(h => h.R) - Kn(e, "holein", 10) : 0;
        hb.ActivateFx = fx; hb.Knockback = 160; hb.Hitstop = 0.05f; hb.Color = AkFire; hb.Sound = "explode"; hb.Unblockable = true;
        return hb;
    }

    // Fuel heaps over the floor: a jittered grid, `share` of its cells (hers always), clear of the trench, his body and the props.
    List<(Vector2 At, float R)> AkFuel(Enemy e, float cell, float share, float rmin, float rmax, bool duck)
    {
        var A = Bounds;
        var list = new List<(Vector2, float)>();
        int nx = Math.Max(1, (int)(A.Width / cell)), ny = Math.Max(1, (int)(A.Height / cell));
        float cw = A.Width / (float)nx, ch = A.Height / (float)ny;
        int hx = Math.Clamp((int)((Player.Pos.X - A.Left) / cw), 0, nx - 1), hy = Math.Clamp((int)((Player.Pos.Y - A.Top) / ch), 0, ny - 1);
        for (int j = 0; j < ny; j++)
            for (int i = 0; i < nx; i++)
            {
                bool hers = duck && i == hx && j == hy;
                if (!hers && Rng.NextSingle() >= share) continue;
                float r = hers ? rmin : rmin + Rng.NextSingle() * (rmax - rmin); // (hers the least: a walk out of it before it burns)
                var at = hers ? Player.Pos : new Vector2(A.Left + (i + 0.5f) * cw + (Rng.NextSingle() - 0.5f) * (cw - 2 * r) * 0.6f, A.Top + (j + 0.5f) * ch + (Rng.NextSingle() - 0.5f) * (ch - 2 * r) * 0.6f);
                at = InArena(at, 8);
                if (AkBrandOn?.Trench is Vector2 c && Vector2.Distance(at, c) < AkBrandOn.Len / 2 + r) continue;
                if (!hers && Vector2.Distance(at, e.Pos) < e.Radius + r) continue;
                list.Add((at, r));
            }
        return list;
    }
}
