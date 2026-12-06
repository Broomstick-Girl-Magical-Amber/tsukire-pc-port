"""apply_movie_audio_default_pc.py - default audio queue limit: 1024 on Android, 64 elsewhere (AP_MOVIE_AUDIO_DEFAULT).

Why: AP_MOVIE_AUDIO_QUEUE raised the audio decoder queue from 64 to 1024 samples so the prologue starts on slow phones.
On PC (fast decoding) that limit made the movie player freeze: videos stop after ~2 s or never start, and so does the
whole game (NX_MOVIE_TRACE: both decoders idle, every game thread waiting). The same build with
NX_MOVIE_AUDIO_PENDING=64 plays the logo and the title background videos fine (60/60 frames shown).

What it does (games/tsukihime_common/movie_core.cpp): the default of NX_MOVIE_AUDIO_PENDING is 1024 when built for
Android and 64 on every other platform. The environment variable still overrides it (64..8192).
Plus one $Markers row in ../tools/recomp_tsukihime.ps1 (after the row of AP_MOVIE_AUDIO_QUEUE).

Idempotent (marker AP_MOVIE_AUDIO_DEFAULT), all or nothing, keeps CRLF and BOM; --remove leaves the files byte for byte.
"""
from _patch import run

MARK = "AP_MOVIE_AUDIO_DEFAULT"
C = "games/tsukihime_common/movie_core.cpp"
RECO = "../tools/recomp_tsukihime.ps1"

A1 = ("        long v = e && *e ? std::strtol(e, nullptr, 10) : 1024;\n"
      "        if (v < 64 || v > 8192) v = 1024;\n")
N1 = ("#ifdef __ANDROID__  // AP_MOVIE_AUDIO_DEFAULT: 1024 only where decoding is slow; on PC it froze the player\n"
      "        constexpr long kDefault = 1024;\n"
      "#else\n"
      "        constexpr long kDefault = 64;\n"
      "#endif\n"
      "        long v = e && *e ? std::strtol(e, nullptr, 10) : kDefault;\n"
      "        if (v < 64 || v > 8192) v = kDefault;\n")

A2 = "    @('both', 'framework\\games\\tsukihime_common\\movie_core.cpp', 'AP_MOVIE_AUDIO_QUEUE', 'apply_movie_audio_queue.py', $false),\n"
N2 = (A2 + "    @('both', 'framework\\games\\tsukihime_common\\movie_core.cpp', 'AP_MOVIE_AUDIO_DEFAULT', 'apply_movie_audio_default_pc.py', $false),\n")

EDITS = [(C, A1, N1), (RECO, A2, N2)]

run(MARK, EDITS, __doc__)