"""apply_android_style.py - a cleaner look for the Android launcher, with less text (AP_ANDROID_STYLE).

The home screen and the recompilation screen get the look of android/java/io/github/tsukire/launcher/Style.java: a night
sky gradient, rounded buttons with "Jugar" and "Recompilar" filled in moon blue, the title as "Tsukihime", the subtitle
and the edition, the state in a card in a plain font and the logs in a dark card.
The home screen says only what is needed: what is wrong if something is (the game did not start, Vulkan), whether it is
ready to play or what is missing, a new version of the port, the dump's name and size, the folder's name and the
number of active mods. The list of data files is no longer shown.

Touches only files outside the framework:
  ../android/java/io/github/tsukire/launcher/Home.java        the look and the shorter state
  ../android/java/io/github/tsukire/launcher/RecompRun.java   the look
Style.java is a file of its own (no patch). Idempotent (marker AP_ANDROID_STYLE), all or nothing, keeps CRLF and BOM,
--remove leaves the files byte for byte as they were (Style.java stays, unused). No row in $Markers.
Apply: cd <root>/framework; private/venv/Scripts/python ../tools/patches/apply_android_style.py
"""
from _patch import run

MARK = "AP_ANDROID_STYLE"
HOME = "../android/java/io/github/tsukire/launcher/Home.java"
RUN = "../android/java/io/github/tsukire/launcher/RecompRun.java"

EDITS = [
    # ---- home screen
    (HOME,
     """        page.setBackgroundColor(Color.rgb(16, 20, 34));
""",
     """        page.setBackground(Style.background());  // AP_ANDROID_STYLE
"""),
    (HOME,
     """        title.setPadding(0, 0, 0, dp(12));
""",
     """        Style.title(title);  // AP_ANDROID_STYLE
"""),
    (HOME,
     """        for (Button b : new Button[] {play, access, pickFolder, switchEdition, pickDump, log, send, cancel}) page.addView(b);
""",
     """        for (Button b : new Button[] {play, access, pickFolder, switchEdition, pickDump, log, send, cancel}) page.addView(b);
        Style.primary(play);  // AP_ANDROID_STYLE
"""),
    (HOME,
     """        status.setPadding(0, dp(12), 0, 0);
""",
     """        Style.card(status);  // AP_ANDROID_STYLE
"""),
    (HOME,
     """        logText.setTypeface(Typeface.MONOSPACE);
""",
     """        Style.logCard(logText);  // AP_ANDROID_STYLE
"""),
    (HOME,
     """        Button b = new Button(this);
""",
     """        Button b = Style.button(this);  // AP_ANDROID_STYLE
"""),
    (HOME,
     """        if (mode == Mode.LOG) return null;
""",
     """        title.setText(Style.heading("Tsukihime", "A piece of blue glass moon", editionName()));  // AP_ANDROID_STYLE
        if (mode == Mode.LOG) return null;
"""),
    (HOME,
     """        status.setTextColor(warn ? Color.rgb(255, 170, 120) : Color.WHITE);
""",
     """        status.setTextColor(warn ? Style.WARN : Style.TEXT);  // AP_ANDROID_STYLE
        title.setText(Style.heading("Tsukihime", "A piece of blue glass moon", editionName()));
"""),
    (HOME,
     """        say(s.toString(), !ready || vulkanProblem);
""",
     """        say(shortState(f, bootError.isFile(), vulkanProblem, failure != null, data, src, libSrc, dump, layers, ready),  // AP_ANDROID_STYLE
            !ready || vulkanProblem);
"""),
    (HOME,
     """    void say(String text, boolean warn) {
""",
     """    // AP_ANDROID_STYLE (apply_android_style.py): the state in a few lines, only what is needed.
    String shortState(String f, boolean bootFailed, boolean vulkanProblem, boolean gpuFailed, boolean data, Source src,
                      File libSrc, File dump, int layers, boolean ready) {
        StringBuilder s = new StringBuilder();
        if (bootFailed) s.append(t("El juego no pudo iniciar la \\u00faltima vez", "The game could not start last time")).append("\\n");
        if (vulkanProblem)
            s.append(gpuFailed ? t("La GPU de este tel\\u00e9fono no sirve, el juego necesita Vulkan 1.1", "This phone's GPU cannot be used, the game needs Vulkan 1.1")
                               : t("Este tel\\u00e9fono no declara Vulkan 1.1, puede cerrarse al iniciar", "This phone declares no Vulkan 1.1, it may stop when it starts"))
             .append("\\n");
        if (s.length() > 0) s.append("\\n");
        boolean otherEdition = src != null && src.programId != programId();
        if (ready) s.append(t("Listo para jugar", "Ready to play"));
        else if (otherEdition) s.append(t("Los datos son de otra edici\\u00f3n, hay que recompilar", "The data is of another edition, it has to be recompiled"));
        else if (!data) s.append(RecompKit.inApk(this) ? t("Falta recompilar el juego", "The game has to be recompiled")
                                                        : t("Faltan datos, c\\u00f3pialos desde el PC", "Data missing, copy it from the PC"));
        else s.append(t("Falta el dump, el\\u00edgelo", "The dump is missing, choose it"));
        s.append("\\n");
        if (data && RecompService.outdated(this, libSrc))
            s.append(t("Hay una versi\\u00f3n nueva, recompila para actualizar", "There is a new version, recompile to update")).append("\\n");
        File d = dump;
        if (d == null && chosenDump() != null && new File(chosenDump()).isFile()) d = new File(chosenDump());
        s.append("\\n").append(t("Dump  ", "Dump  "))
         .append(d != null ? d.getName() + String.format(Locale.ROOT, "  %.1f GB", d.length() / 1e9)
                           : src != null ? src.hint + t("  no encontrado", "  not found") : t("sin elegir", "not chosen"));
        s.append("\\n").append(t("Carpeta  ", "Folder  ")).append(new File(f).getName());
        if (layers > 0) s.append("\\n").append(t("Mods activos  ", "Active mods  ")).append(layers);
        return s.toString();
    }

    void say(String text, boolean warn) {
"""),
    # ---- recompilation screen
    (RUN,
     """        page.setBackgroundColor(Color.rgb(16, 20, 34));
""",
     """        page.setBackground(Style.background());  // AP_ANDROID_STYLE
"""),
    (RUN,
     """        title.setPadding(0, 0, 0, dp(12));
""",
     """        Style.title(title);  // AP_ANDROID_STYLE
"""),
    (RUN,
     """        status.setPadding(0, dp(12), 0, dp(8));
""",
     """        Style.card(status);  // AP_ANDROID_STYLE
        LinearLayout.LayoutParams sp = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        sp.setMargins(0, dp(6), 0, dp(8));
        status.setLayoutParams(sp);
"""),
    (RUN,
     """        bar = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
""",
     """        Style.primary(go);  // AP_ANDROID_STYLE
        bar = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
"""),
    (RUN,
     """        lines.setTypeface(Typeface.MONOSPACE);
""",
     """        Style.logCard(lines);  // AP_ANDROID_STYLE
"""),
    (RUN,
     """        Button b = new Button(this);
""",
     """        Button b = Style.button(this);  // AP_ANDROID_STYLE
"""),
    (RUN,
     """        int color = Color.WHITE;
""",
     """        int color = Style.TEXT;  // AP_ANDROID_STYLE
"""),
]

if __name__ == "__main__":
    run(MARK, EDITS, __doc__)
