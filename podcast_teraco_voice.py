#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ポッドキャストの「てらこ先生」の台詞を Teraco Voice（本人の声・0円）で作り直す。

Teraco Voice ＝ 講義メーカー（~/.claude/skills/teraco-movie）の `--use terako`。
GPT-SoVITS のゼロショット（追加学習なし・見本 ref_B.wav）で、このMacの中だけで動く。
ミカは従来どおり edge-tts（クラウド・0円）。

  python3 podcast_teraco_voice.py podcast/script-2026-09-04.txt --out /tmp/test.mp3

作った台詞ごとの音声は podcast/.work/<台本名>/ に残す（途中で落ちても続きから。--clean で捨てて作り直し）。

GitHub Actions では動かない（Mac専用）ので、朝の自動処理とは別に Mac 側で走らせる前提。
"""
import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from generate_podcast import preprocess_for_tts                     # noqa: E402
from generate_podcast_dialogue import (                             # noqa: E402
    parse_dialogue, _voice_params_for, _tts_segment_async, _run_async,
)

SKILL     = Path.home() / ".claude/skills/teraco-movie"
SOVITS_PY = Path.home() / ".openclaw/workspace/GPT-SoVITS/.venv/bin/python"
VOICE_KEY = "terako"          # voice.json の項目名（＝Teraco Voice）
SIL_SAME, SIL_CHANGE = 0.25, 0.5   # 同一話者／話者交代の間（秒）。従来と同じ
# 2つの声の音量をそろえる基準。**ピークではなく平均で合わせる。**
# ピークだけ合わせると、抑揚の大きい Teraco Voice は平均が -23dB まで下がり、
# edge-tts のミカ（-17dB）より小さく聞こえた（2026-09-08 藤崎さんの指摘・実測）。
TARGET_MEAN_DB = -16.0        # 話している間の平均音量。ポッドキャストの一般的な水準
CEILING_DB     = -1.5         # 仕上げのリミッターで頭を抑える高さ（音割れ防止）
COMP_THRESHOLD_DB = -20       # ここより大きい音だけ圧縮する
COMP_RATIO        = 3         # 圧縮の強さ。上げすぎると声が平板になる
# てらこ先生の音量を、ミカを基準にどれだけずらすか。**マイナス＝少し小さく。**
# 人の声は倍音が豊かで、合成音声と同じ数値でも「圧」が強く出る。実際に聴き比べたところ、
# 同じ音量（±0）では「僕の声が大きすぎる」、+1.5/+3dB は「迫力がありすぎる」となり、
# -1dB と -2dB が「どちらもちょうどいい」。迫力を残せる -1dB を採用した
# （2026-09-08 藤崎さんが5段階のテスト盤を聴いて決定）。
TERAKO_BOOST_DB = float(os.environ.get("TERAKO_BOOST_DB", -1.0))
# 声の仕上げ（2026-10-26 藤崎さんが6通りの聞き比べで「5」に決定）：二人とも「こもり」を取り、イロハさんを少し小さく。
# イロハさん（奥さんの声のクローン）は低いところ（200〜300Hz）が強く、言葉がはっきりする高さ（1,000〜1,500Hz）が弱かった。
# てらこ先生も高いところが少なめ。音量は耳の感じ方の物差し（LUFS）で、イロハさんがてらこ先生より 1.3 大きかったので、
# そろえたうえでイロハさんを 0.7 下げる（藤崎さん「まだいろはさんの方が若干大きく聞こえる」）。
# 音量は台詞ごとに LUFS で測ってそろえる（無音の長さでずれないように。平均の強さ〔mean_volume〕だと女性の声が大きく聞こえた）
POLISH_EQ = {
    "てらこ先生": "highpass=f=80,equalizer=f=200:t=q:w=1.2:g=-3,equalizer=f=2500:t=q:w=1:g=2.5,equalizer=f=5000:t=q:w=1:g=1.5",
    "イロハ": "highpass=f=100,equalizer=f=250:t=q:w=1.2:g=-5,equalizer=f=1250:t=q:w=1:g=3,equalizer=f=3000:t=q:w=1:g=1.5",
}
# 2026-10-26 イロハさんを新しい声 v2（整えた録音から作り直したクローン）に替え、聞き比べの「7番（合わせ技）」に決定：
# 出だしの小さな「ん」をやわらげる（頭の無音を詰めて 35ms でなめらかに立ち上げ、60ms の間を戻す）＋高いところを少し足して明るく。
POLISH_EQ["イロハ"] = ("silenceremove=start_periods=1:start_threshold=-45dB,afade=t=in:d=0.035,adelay=60,"
                      + POLISH_EQ["イロハ"] + ",equalizer=f=4200:t=q:w=1:g=2,highshelf=f=8000:g=1.5")
POLISH_LUFS = {"てらこ先生": -19.0, "イロハ": -19.7}   # 10/26 の回の てらこ先生（-19.3）とほぼ同じ大きさ。イロハさんは 0.7 下


def _lufs(path):
    import re as _re
    e = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path), "-af", "ebur128", "-f", "null", "-"],
                       capture_output=True, text=True).stderr
    m = _re.findall(r"I:\s+(-?[\d.]+) LUFS", e)
    v = float(m[-1]) if m else None
    return v if v is not None and v > -60 else None


def polish(path: Path, speaker: str):
    """声の仕上げ（こもり取りと、LUFS で音量をそろえる）。イロハさんは奥さんの声（Iroha）のときだけ。
    測れない（短すぎる）台詞は、こもり取りだけかけて音量はそのまま。"""
    eq = POLISH_EQ.get(speaker)
    if not eq or (speaker == "イロハ" and "Iroha" not in MIKA_USED.get("name", "")):
        return
    tmp = path.with_suffix(".eq.wav")
    if subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(path), "-af", eq,
                       "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le", str(tmp)], capture_output=True).returncode:
        tmp.unlink(missing_ok=True)
        return
    now = _lufs(tmp)
    gain = max(-12.0, min(12.0, (POLISH_LUFS[speaker] - now) if now is not None else 0.0))
    out = path.with_suffix(".pol.wav")
    r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(tmp),
                        "-af", f"volume={gain:.2f}dB,alimiter=limit={10 ** (CEILING_DB / 20):.3f}",
                        "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le", str(out)], capture_output=True)
    tmp.unlink(missing_ok=True)
    if r.returncode == 0 and out.exists() and out.stat().st_size:
        out.replace(path)
    else:
        out.unlink(missing_ok=True)


def _tidy_for_teraco(text: str) -> str:
    """てらこ先生の台詞の下ごしらえ（読み替え辞書だけ）。どの声でも共通。"""
    return preprocess_for_tts(text)


def _exclaim_for_sovits(text: str) -> str:
    """0円の Teraco Voice だけに使う手直し。呼びかけのあとの読点は語尾が伸びるので「！」にする。

    ElevenLabs の声にこれを渡すと「みなさん！」を元気よく読み、藤崎さんから
    「冒頭が元気すぎる。そんな人間じゃない。落ち着いた口調で入ってほしい」と指摘された
    （2026-10-02、スマホニュースのセッションで判明）。なので sovits に渡す直前にだけかける。
    """
    for name in ("イロハさん", "ミカさん", "みなさん", "リスナーのみなさん"):
        text = text.replace(name + "、", name + "！")
    return text


ELEVEN_RESERVE = 3000   # 月の残りがこれを切ったら 0円の Teraco Voice に切り替える（他の用途の分を残す）


def _eleven():
    """ElevenLabs（本人の声・有料クローン）の部品。Teraco Studio の設定と鍵を共用する。使えなければ None。"""
    if os.environ.get("TERACO_VOICE_ENGINE", "") == "free":
        return None
    try:
        sys.path.insert(0, str(Path.home() / ".openclaw/workspace/terako-sensei"))
        import video_factory as vf
        import app as studio
        cfg = studio.load_config()
        if not vf._eleven_key() or not cfg.get("elevenlabs_voice_id"):
            return None
        return vf, cfg
    except Exception:
        return None


ENGINE_USED = {"eleven": 0, "sovits": 0}   # 今回どの声で何件作ったか（台帳に正しく書くため）

# ---- 声の枠の台帳と1本の上限（2026-12-09 藤崎さんの新しい設計・~/ai-office/bin/voice_ledger.py）----
sys.path.insert(0, str(Path.home() / "ai-office" / "bin"))
import voice_ledger                                                    # noqa: E402
PROGRAM = os.environ.get("VOICE_PROGRAM", "AIニュース")   # 台帳に書く番組名（スマホニュースは make_episode.py が書き換える）
KIND = os.environ.get("VOICE_KIND", "本番")              # 本番／作り直し／サンプル
SENT = {"chars": 0}                                       # 今回 ElevenLabs に実際に送った字数


class OverCap(SystemExit):
    """台本が1本の上限（ElevenLabs に送る字数）を超えている。超えたまま作らない。"""


def _teraco_tag() -> str:
    ev = _eleven()
    return (ev[1].get("elevenlabs_tag", "[calm]") if ev else "[calm]") or ""


def count_sent(segments) -> int:
    """この台本を全部 ElevenLabs で作ったときに送る字数（話者札は除く・タグと読み替え後の文字は含む）。"""
    return voice_ledger.sent_chars([(s, _tidy_for_teraco(t)) for s, t in segments], _teraco_tag())


def synth_teraco(jobs, log):
    """てらこ先生の台詞を作る。2026-10-02 から ElevenLabs の本人の声（C案）を優先し、
    残りが少ない・失敗したときは、その分だけ 0円の Teraco Voice で作る（番組を止めない）。"""
    ev = _eleven()
    if ev:
        vf, cfg = ev
        u = vf.eleven_usage()
        need = sum(len(j["text"]) for j in jobs)
        left = (u.get("limit", 0) - u.get("used", 0)) if u.get("ok") else 0
        if u.get("ok") and left - need >= ELEVEN_RESERVE:
            log.write(f"ElevenLabs（本人の声）で {len(jobs)} 件・約{need}字（今月の残り {left}）\n"); log.flush()
            rest = []
            for j in jobs:
                try:
                    vf.tts_elevenlabs(j["text"], Path(j["out"]), cfg)
                    ENGINE_USED["eleven"] += 1
                    tag = cfg.get("elevenlabs_tag", "[calm]")
                    SENT["chars"] += len((tag + " " + j["text"]) if tag else j["text"])
                except Exception as e:
                    log.write(f"ElevenLabs 失敗 → 0円の声で作ります: {e}\n"); rest.append(j)
            if not rest:
                return
            jobs = rest
        else:
            log.write(f"ElevenLabs の残りが少ないので 0円の声で作ります（残り {left}・今回 約{need}字）\n")
    _synth_sovits(jobs, log)
    ENGINE_USED["sovits"] += len(jobs)


def _voice_label() -> str:
    """台帳（voices.json）に書く声の名前。以前は実際の声に関係なく「Teraco Voice 1.0」と
    書いていて、ElevenLabs で作った日も0円の声に見えた（2026-10-04 に判明）。"""
    e, f = ENGINE_USED["eleven"], ENGINE_USED["sovits"]
    if e and not f:
        return "ElevenLabs（本人の声）"
    if e and f:
        return f"ElevenLabs（本人の声）{e}件＋{PRODUCT} {_product_version()} {f}件"
    if f:
        return f"{PRODUCT} {_product_version()}"
    return "作り済みの台詞を再利用"


def _synth_sovits(jobs, log):
    """てらこ先生の台詞をまとめて1回のモデル読み込みで作る（sovits_say.py）。"""
    # 種42（sovits_say.py の既定）はこの声だと20件中16件が空振り（無音・同じ音の繰り返し）になった。
    # 種1019から始めると6件中6件が1回で合格（2026-09-05 実測）。作成時間が約70分→約7分。
    env = dict(os.environ, TERAKO_VOICE=VOICE_KEY, TERAKO_SEED=os.environ.get("TERAKO_SEED", "1019"))
    jobs = [dict(j, text=_exclaim_for_sovits(j["text"])) for j in jobs]
    r = subprocess.run([str(SOVITS_PY), str(SKILL / "sovits_say.py")],
                       input=json.dumps(jobs, ensure_ascii=False).encode(),
                       capture_output=True, env=env)
    log.write(r.stdout.decode("utf-8", "replace"))
    if r.returncode != 0:
        log.write(r.stderr.decode("utf-8", "replace")[-2000:])
        raise SystemExit("Teraco Voice の読み上げに失敗しました（log を見てください）")


def trim_pauses(wav: Path):
    r = subprocess.run([str(SOVITS_PY), str(SKILL / "trim_pauses.py"), str(wav), "--out", str(wav)],
                       capture_output=True)
    if r.returncode != 0:
        print(f"  ！ 間の詰めに失敗（そのまま使う）: {wav.name} {r.stderr.decode('utf-8','replace')[-200:]}")


def _mean_peak(path) -> tuple:
    """音声の平均音量とピークを測る（dB）。"""
    out = subprocess.run(["ffmpeg", "-i", str(path), "-af", "volumedetect", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    mean = peak = None
    for line in out.splitlines():
        if "mean_volume" in line:
            mean = float(line.split("mean_volume:")[1].split("dB")[0])
        elif "max_volume" in line:
            peak = float(line.split("max_volume:")[1].split("dB")[0])
    return mean, peak


def to_pcm(src: Path, dst: Path, boost_db: float = 0.0):
    """どの声も 24kHz mono 16bit wav にそろえ、平均音量を TARGET_MEAN_DB に合わせる。

    boost_db を渡すと、その話者だけ目標より大きくする。

    2段階で処理する。先に圧縮だけかけ、**その結果をもう一度測ってから**音量を合わせる。
    1回で済ませると、圧縮でどれだけ下がったかを見ずに持ち上げ幅を決めることになり、
    元から大きい声（ミカ）は下がりすぎ、小さい声（てらこ先生）は上がりすぎる
    （2026-09-08 に実際に逆転した。てらこ先生 -17.9dB 対 ミカ -21.1dB）。
    """
    # 1段目: 飛び出たピークだけを軽く抑える
    tmp = dst.with_suffix(".pre.wav")
    subprocess.run(["ffmpeg", "-y", "-i", str(src),
                    "-af", f"acompressor=threshold={COMP_THRESHOLD_DB}dB:ratio={COMP_RATIO}"
                           ":attack=5:release=120",
                    "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le", str(tmp)],
                   capture_output=True, check=True)
    # 2段目: 圧縮後の平均を測り、目標に合わせて持ち上げる（頭はリミッターで抑える）
    mean, _ = _mean_peak(tmp)
    gain = (TARGET_MEAN_DB + boost_db) - mean if mean is not None else 0.0
    subprocess.run(["ffmpeg", "-y", "-i", str(tmp),
                    "-af", f"volume={gain:.2f}dB,alimiter=limit={10 ** (CEILING_DB / 20):.3f}",
                    "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le", str(dst)],
                   capture_output=True, check=True)
    tmp.unlink(missing_ok=True)


MIKA_USED = {"name": "", "eleven": 0, "edge": 0}


def _mika_choice() -> dict:
    """設定（monetize_config.json の podcast.mika_voice）から、今のミカの声を選ぶ。"""
    try:
        import monetize
        pod = monetize.load_config().get("podcast", {})
        voices = pod.get("mika_voices", {})
        n = str(os.environ.get("MIKA_VOICE", pod.get("mika_voice", 0)))
        v = dict(voices.get(n) or voices.get("0") or {"name": "Nanami", "engine": "edge"})
        v["settings"] = {**voices.get("settings", {}), **v.get("settings", {})}   # 声ごとの設定があれば上書き
        return v
    except Exception:
        return {"name": "Nanami", "engine": "edge", "settings": {}}


def _mika_file(tmp: Path, i: int) -> Path:
    """その台詞のミカの音声。ElevenLabs で作ったもの（wav）を優先し、無ければ edge-tts（mp3）。"""
    w = tmp / f"m_{i:04d}.wav"
    return w if w.exists() and w.stat().st_size else tmp / f"m_{i:04d}.mp3"


def _eleven_tts_plain(text: str, out: Path, voice_id: str, st: dict):
    """ElevenLabs のライブラリの声で読む（てらこ先生用の [calm] などの指示は付けない）。"""
    import urllib.request
    sys.path.insert(0, str(Path.home() / ".openclaw/workspace/terako-sensei"))
    import video_factory as vf
    body = {"text": text, "model_id": st.get("model", "eleven_v4"), "language_code": "ja",
            "voice_settings": {"stability": st.get("stability", 0.7), "similarity_boost": st.get("similarity", 0.75),
                               "use_speaker_boost": st.get("speaker_boost", True), "speed": st.get("speed", 0.95)}}
    req = urllib.request.Request(
        f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}?output_format=mp3_44100_128",
        data=json.dumps(body).encode("utf-8"),
        headers={"xi-api-key": vf._eleven_key(), "Content-Type": "application/json"})
    mp3 = out.with_suffix(".eleven.mp3")
    mp3.write_bytes(urllib.request.urlopen(req, timeout=180).read())
    af = []
    if st.get("semitone"):   # 2026-10-17 イロハさんを明るく：速さは変えずに声の高さだけ上げる
        r = 2 ** (float(st["semitone"]) / 12)
        af = ["-af", f"asetrate=44100*{r},aresample=44100,atempo={1 / r}"]
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(mp3), *af, "-ar", "44100", "-ac", "1",
                    "-c:a", "pcm_s16le", str(out)], check=True)
    mp3.unlink(missing_ok=True)


def synth_mika(items, tmp: Path, log):
    """ミカの台詞を作る。1〜3番は ElevenLabs、0番か使えないときは無料の edge-tts。
    てらこ先生と同じく、月の残りが ELEVEN_RESERVE を切りそうなら無料の声で作る（番組を止めない）。"""
    choice = _mika_choice()
    MIKA_USED["name"] = choice.get("name", "")
    todo = [(i, t) for i, t in items if not _mika_file(tmp, i).exists()]
    if not todo:
        return
    rest = todo
    if choice.get("engine") == "elevenlabs" and os.environ.get("TERACO_VOICE_ENGINE", "") != "free":
        ev = _eleven()
        need = sum(len(t) for _, t in todo)
        left = 0
        if ev:
            u = ev[0].eleven_usage()
            left = (u.get("limit", 0) - u.get("used", 0)) if u.get("ok") else 0
        if ev and left - need >= ELEVEN_RESERVE:
            log.write(f"イロハ：ElevenLabs の {choice['name']} で {len(todo)} 件・約{need}字（今月の残り {left}）\n"); log.flush()
            rest = []
            for i, t in todo:
                try:
                    _eleven_tts_plain(_tidy_for_teraco(t), tmp / f"m_{i:04d}.wav",
                                      choice["voice_id"], choice.get("settings", {}))
                    MIKA_USED["eleven"] += 1
                    SENT["chars"] += len(_tidy_for_teraco(t))
                except Exception as e:
                    log.write(f"イロハ：ElevenLabs 失敗 → 無料の声で作ります: {e}\n"); rest.append((i, t))
        else:
            log.write(f"イロハ：ElevenLabs の残りが少ないか使えないので、無料の声で作ります（残り {left}）\n")
    if rest:
        log.write(f"イロハ：無料の声（edge-tts）で {len(rest)} 件\n"); log.flush()
        p = _voice_params_for("イロハ")
        for i, t in rest:
            _run_async(_tts_segment_async(t, p["voice"], tmp / f"m_{i:04d}.mp3", rate=p["rate"], pitch=p["pitch"]))
            MIKA_USED["edge"] += 1


def _mika_label() -> str:
    e, f = MIKA_USED["eleven"], MIKA_USED["edge"]
    if e and not f:
        return f"ElevenLabs {MIKA_USED['name']}"
    if e and f:
        return f"ElevenLabs {MIKA_USED['name']} {e}件＋edge-tts Nanami {f}件"
    return "edge-tts ja-JP-NanamiNeural"


def build(script_path: Path, out_mp3: Path, log):
    segments = parse_dialogue(script_path.read_text(encoding="utf-8"))
    if not segments:
        raise SystemExit("台本に [てらこ先生]/[イロハ] の行がありません")
    n_t = sum(1 for s, _ in segments if s == "てらこ先生")
    log.write(f"台詞 {len(segments)} 件（てらこ先生 {n_t}／イロハ {len(segments) - n_t}）\n")
    cap = voice_ledger.CAPS.get(PROGRAM)
    total = count_sent(segments)
    log.write(f"{PROGRAM}：ElevenLabs に送る字数 {total}字（上限 {cap or 'なし'}）\n"); log.flush()
    if cap and total > cap and os.environ.get("TERACO_VOICE_ENGINE", "") != "free":
        raise OverCap(f"{PROGRAM} の台本が上限を超えています（{total}字 ＞ {cap}字）。縮めてから作ります（超えたまま作らない）")
    SENT["chars"] = 0

    work = HERE / "podcast" / ".work" / script_path.stem
    work.mkdir(parents=True, exist_ok=True)
    if True:
        tmp = work
        # 1) てらこ先生 → Teraco Voice（まとめて。作り済みの分は飛ばす＝途中で落ちてもやり直しが速い）
        jobs = [{"text": _tidy_for_teraco(t), "out": str(tmp / f"t_{i:04d}.wav")}
                for i, (s, t) in enumerate(segments) if s == "てらこ先生"]
        todo = [j for j in jobs if not (Path(j["out"]).exists() and Path(j["out"]).stat().st_size > 0)]
        log.write(f"Teraco Voice で {len(todo)} 件を作成中（作り済み {len(jobs) - len(todo)} 件）...\n"); log.flush()
        if todo:
            synth_teraco(todo, log)
            for j in todo:
                trim_pauses(Path(j["out"]))

        # 2) イロハ（2026-10-04 に「ミカ」から改名。設定 podcast.mika_voice の番号の声。ElevenLabs が使えないときは無料の edge-tts）
        synth_mika([(i, t) for i, (s, t) in enumerate(segments) if s == "イロハ"], tmp, log)

        # 3) そろえて結合
        entries, prev = [], ""
        for i, (s, _) in enumerate(segments):
            src = tmp / (f"t_{i:04d}.wav" if s == "てらこ先生" else _mika_file(tmp, i).name)
            if not src.exists() or src.stat().st_size == 0:
                log.write(f"  ！ {i} 番（{s}）が作れていないので飛ばします\n")
                continue
            dst = tmp / f"p_{i:04d}.wav"
            to_pcm(src, dst, TERAKO_BOOST_DB if s == "てらこ先生" else 0.0)
            polish(dst, s)
            if prev:
                sil = tmp / ("sil_same.wav" if prev == s else "sil_change.wav")
                if not sil.exists():
                    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono",
                                    "-t", str(SIL_SAME if prev == s else SIL_CHANGE),
                                    "-c:a", "pcm_s16le", str(sil)], capture_output=True, check=True)
                entries.append(sil)
            entries.append(dst)
            prev = s
        lst = tmp / "concat.txt"
        lst.write_text("".join(f"file '{e}'\n" for e in entries))
        out_mp3.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst),
                        "-ar", "44100", "-ac", "2", "-c:a", "libmp3lame", "-b:a", "80k",
                        "-write_xing", "1", "-id3v2_version", "3", str(out_mp3)],
                       capture_output=True, check=True)
    dur = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", str(out_mp3)], capture_output=True, text=True).stdout.strip()
    log.write(f"できました {out_mp3}  {float(dur or 0)/60:.1f}分\n")
    # 実際に ElevenLabs で作った字数を台帳へ（作り済みを使い回した台詞は0字）
    voice_ledger.record(PROGRAM, SENT["chars"], date=_date_of(script_path), kind=KIND,
                        note=f"{out_mp3.name}・{float(dur or 0):.0f}秒・台本全体 {total}字")
    log.write(f"台帳：今回 ElevenLabs で作った字数 {SENT['chars']}字\n")
    # 台本を音声に合わせて流すための秒数（本番の音声 podcast/ai-news-DATE.mp3 のときだけ）
    if out_mp3.name.startswith("ai-news-") and out_mp3.parent == HERE / "podcast":
        times = out_mp3.with_name(out_mp3.name.replace("ai-news-", "times-").replace(".mp3", ".json"))
        if write_times(work, times, len(segments)):
            log.write(f"台詞の開始秒を書きました {times.name}\n")


def _date_of(path: Path) -> str:
    import re as _re
    m = _re.search(r"\d{4}-\d{2}-\d{2}", str(path))
    return m.group(0) if m else ""


SHRINK_MODEL = "opus"   # 台本を縮める係（Claude Code のサブスク枠・追加費用なし）


def shrink_script(script_path: Path, log, tries: int = 2) -> bool:
    """台本が上限を超えていたら、Claude（サブスク枠）に縮めてもらう。元の台本は 〜.縮める前.txt に残す。
    戻り値 True＝上限内になった（または初めから上限内）。"""
    import shutil as _sh
    cap = voice_ledger.CAPS.get(PROGRAM)
    for n in range(tries + 1):
        segs = parse_dialogue(script_path.read_text(encoding="utf-8"))
        total = count_sent(segs)
        if not cap or total <= cap:
            if n:
                log.write(f"縮めました：{total}字（上限 {cap}字）\n")
            return True
        if n == tries:
            break
        raw = sum(len(t) for _, t in segs)
        target = int(raw * (cap * 0.94) / total)      # タグと読み替えで増える分を見込んで、話す文の字数の目安にする
        keep = script_path.with_name(script_path.stem + ".縮める前.txt")
        if not keep.exists():
            _sh.copy2(script_path, keep)
        log.write(f"{PROGRAM} の台本が上限を超えています（{total}字 ＞ {cap}字）→ 話す文を約{target}字に縮めます（{n + 1}回目）\n"); log.flush()
        exe = _sh.which("claude") or str(Path.home() / ".npm-global/bin/claude")
        env = os.environ.copy()
        for k in ("ANTHROPIC_API_KEY", "CLAUDE_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
            env.pop(k, None)          # 従量課金の鍵は使わない（サブスク枠だけ）
        prompt = (f"次のラジオ台本を、話す文の合計が{int(target * 0.9)}〜{target}字（話者札は数えない）になるように縮めてください。"
                  f"{target}字は超えないこと。ただし短くしすぎない（{int(target * 0.9)}字は下回らない）。\n"
                  "決まり：\n- 行の形 [てらこ先生] 〜 ／ [イロハ] 〜 はそのまま。話者札の名前を変えない\n"
                  "- 冒頭のあいさつと最後の締めは残す。取り上げる話題の数を減らすか、例え話・くり返しを削って縮める\n"
                  "- 事実（数字・日付・会社名）は変えない。新しい事実を足さない\n"
                  "- 返事は台本だけ（前置き・説明・コードフェンスなし）\n\n"
                  + script_path.read_text(encoding="utf-8"))
        try:
            r = subprocess.run([exe, "-p", "--output-format", "json", "--model", SHRINK_MODEL],
                               input=prompt, capture_output=True, text=True, timeout=900, env=env)
            new = str(json.loads(r.stdout).get("result", "")).strip()
        except Exception as e:
            log.write(f"縮める係が動きませんでした: {e}\n"); return False
        if not parse_dialogue(new):
            log.write("縮めた台本の形が崩れていたので使いません\n"); continue
        script_path.write_text(new + "\n", encoding="utf-8")
    log.write(f"縮めても上限内になりませんでした（{PROGRAM}・上限 {cap}字）。音声は作りません\n")
    return False


VOICES_FILE = HERE / "podcast" / "voices.json"   # どの回がどの声で作られたかの台帳（サイトにも載せられる）
PRODUCT = "Teraco Voice"


def _product_version() -> str:
    try:
        v = json.loads((SKILL / "voice.json").read_text(encoding="utf-8"))["voices"][VOICE_KEY]
        return v.get("product_version", "?")
    except Exception:
        return "?"


def publish(date_str: str, log) -> int:
    """その日の回を Teraco Voice 版に差し替えて公開する（Mac の定時ジョブから呼ばれる）。

    戻り値 0=差し替えた／2=まだ台本が無い（クラウド側が未完了）／3=差し替え済み／4=上限内に縮められなかった
    """
    from datetime import datetime
    from generate_podcast import update_feed
    script = HERE / "podcast" / f"script-{date_str}.txt"
    mp3    = HERE / "podcast" / f"ai-news-{date_str}.mp3"
    voices = json.loads(VOICES_FILE.read_text(encoding="utf-8")) if VOICES_FILE.exists() else {}
    if date_str in voices:
        log.write(f"{date_str} は差し替え済み\n"); return 3
    # クラウド側の配信が済んだかは「台本があり、台帳か手元に音声がある」で見る
    # （2026-10-05 から音声は R2 に置き、リポジトリには入らない）
    import podcast_store
    if not script.exists() or not podcast_store.has_audio(date_str):
        log.write(f"{date_str} の台本または音声がまだ無い（クラウド側の配信待ち）\n"); return 2
    # 1本の上限（ElevenLabs に送る字数）を超えていたら、先に台本を縮める（2026-12-09〜・超えたまま作らない）
    if not shrink_script(script, log):
        return 4
    build(script, mp3, log)
    # フィードに載せてよいかの判定（generate_podcast._feed_ready）が voices.json を見るので、
    # update_feed より先に「本人の声にした」と記録しておく
    voices[date_str] = {"teraco": _voice_label(), "mika": _mika_label()}
    VOICES_FILE.write_text(json.dumps(voices, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    update_feed(datetime.strptime(date_str, "%Y-%m-%d"), mp3)
    log.write(f"{date_str} を {_voice_label()} に差し替えました\n")
    return 0


def write_times(work: Path, out_json: Path, n_segments: int) -> bool:
    """台詞ごとの開始秒を書き出す（プレイヤーが音声に合わせて台本を光らせ、流すのに使う）。

    結合に使った concat.txt を頭から順にたどり、p_NNNN.wav が始まる秒を NNNN 番の台詞に当てる。
    作れずに飛ばした台詞は null。スマホニュースの build_page._timings と同じ考え方。
    """
    import wave
    lst = work / "concat.txt"
    if not lst.exists():
        return False
    t, times = 0.0, [None] * n_segments
    for line in lst.read_text().splitlines():
        p = Path(line.strip()[6:-1])
        if p.name.startswith("p_"):
            i = int(p.stem[2:])
            if i < n_segments:
                times[i] = round(t, 2)
        with wave.open(str(p)) as w:
            t += w.getnframes() / w.getframerate()
    out_json.write_text(json.dumps(times) + "\n", encoding="utf-8")
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("script", nargs="?", help="podcast/script-YYYY-MM-DD.txt（試作用）")
    ap.add_argument("--out", help="書き出す mp3（試作用）")
    ap.add_argument("--publish", metavar="YYYY-MM-DD", help="その日の回を本番差し替え（feed/episodes も更新）")
    ap.add_argument("--clean", action="store_true", help="作り済みの台詞音声を捨てて全部作り直す")
    a = ap.parse_args()
    if a.publish:
        if a.clean:
            import shutil
            shutil.rmtree(HERE / "podcast" / ".work" / f"script-{a.publish}", ignore_errors=True)
        sys.exit(publish(a.publish, sys.stdout))
    if not (a.script and a.out):
        ap.error("試作は 台本 と --out、本番は --publish 日付 を指定してください")
    if a.clean:
        import shutil
        shutil.rmtree(HERE / "podcast" / ".work" / Path(a.script).stem, ignore_errors=True)
    build(Path(a.script), Path(a.out), sys.stdout)


if __name__ == "__main__":
    main()
