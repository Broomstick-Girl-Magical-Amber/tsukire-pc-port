"""apply_android_texts.py - the Android launcher's texts without ":" or parentheses (AP_ANDROID_TEXTS).

Everything the player reads in the Android app (the home screen, the recompilation screen, its dialogs and notification,
the names of the steps) is written without colons or parentheses: commas, periods and "en"/"in" instead. Code, logs
(nx.log, recomp_phone.log) and the readme are not changed.

Builds on the consolidated AP_ANY_CONTAINER, AP_ANDROID_HOME_TIDY, AP_ANDROID_LIB_CHECK, AP_ANDROID_EDITION_PICK and
AP_ANDROID_KEYS_PICK (their texts are changed here). Touches only files outside the framework:
  ../android/java/io/github/tsukire/launcher/Home.java, RecompRun.java, RecompService.java, RecompKit.java
  ../android/recomp/phone_recomp.py (the name of step 2)
Idempotent (marker AP_ANDROID_TEXTS), all or nothing, keeps CRLF and BOM, --remove leaves the files byte for byte as
they were. No row in $Markers of recomp_tsukihime.ps1.
Apply: cd <root>/framework; private/venv/Scripts/python ../tools/patches/apply_android_texts.py
"""
from _patch import run

MARK = "AP_ANDROID_TEXTS"

EDITS = [
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''                say(t("Elige la carpeta del port: una con tu dump .xci/.nsp y prod.keys adentro, para recompilar el juego "
''',
     '''                say(t("Elige la carpeta del port, una con tu dump .xci/.nsp y prod.keys adentro, para recompilar el juego "  // AP_ANDROID_TEXTS
'''),
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''                      "Choose the port folder: one with your .xci/.nsp dump and prod.keys inside, to recompile the game "
''',
     '''                      "Choose the port folder, one with your .xci/.nsp dump and prod.keys inside, to recompile the game "
'''),
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''            say(t("Elige la carpeta del port: la que copiaste del PC, con data/" + dataSub().substring(5) + " adentro.\\n"
                + "(tools/android/phone_data.ps1 la prepara en el PC.)",
                  "Choose the port folder: the one copied from the PC, with data/" + dataSub().substring(5) + " inside.\\n"
                + "(tools/android/phone_data.ps1 makes it on the PC.)"), true);
''',
     '''            say(t("Elige la carpeta del port, la que copiaste del PC con data/" + dataSub().substring(5) + " adentro.\\n"
                + "La prepara en el PC tools/android/phone_data.ps1.",  // AP_ANDROID_TEXTS
                  "Choose the port folder, the one copied from the PC with data/" + dataSub().substring(5) + " inside.\\n"
                + "tools/android/phone_data.ps1 makes it on the PC."), true);
'''),
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''t("El juego no pudo iniciar la \\u00faltima vez:\\n", "The game could not start last time:\\n")''',
     '''t("El juego no pudo iniciar la \\u00faltima vez.\\n", "The game could not start last time.\\n")'''),
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''t("La \\u00faltima vez el juego se cerr\\u00f3 porque la GPU no sirve:\\n  ", "Last time the game stopped because the GPU cannot be used:\\n  ")''',
     '''t("La \\u00faltima vez el juego se cerr\\u00f3 porque la GPU no sirve.\\n  ", "Last time the game stopped because the GPU cannot be used.\\n  ")'''),
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''" y el juego necesita Vulkan 1.1: lo m\\u00e1s probable es que se cierre al iniciar.\\n\\n",''',
     '''" y el juego necesita Vulkan 1.1, as\\u00ed que lo m\\u00e1s probable es que se cierre al iniciar.\\n\\n",'''),
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''" and the game needs Vulkan 1.1: it will most likely stop when it starts.\\n\\n"''',
     '''" and the game needs Vulkan 1.1, so it will most likely stop when it starts.\\n\\n"'''),
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''        s.append(t("Carpeta: ", "Folder: ")).append(f).append("\\n\\n");
''',
     '''        s.append(t("Carpeta del port ", "Port folder ")).append(f).append("\\n\\n");  // AP_ANDROID_TEXTS
'''),
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''t("c\\u00f3digo del juego (android/" + libName() + ")", "game code (android/" + libName() + ")")''',
     '''t("c\\u00f3digo del juego en android/" + libName(), "game code in android/" + libName())'''),
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''t("m\\u00f3dulos del juego (analysis)", "game modules (analysis)")''',
     '''t("m\\u00f3dulos del juego en analysis", "game modules in analysis")'''),
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''t("tabla del RomFS (romfs_source.bin)", "RomFS table (romfs_source.bin)")''',
     '''t("tabla del RomFS en romfs_source.bin", "RomFS table in romfs_source.bin")'''),
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''t("shaders (spirv)", "shaders (spirv)")''',
     '''t("shaders en spirv", "shaders in spirv")'''),
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''t("fuente (fonts/shared_0.ttf)", "font (fonts/shared_0.ttf)")''',
     '''t("fuente en fonts/shared_0.ttf", "font in fonts/shared_0.ttf")'''),
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''t("iconos del HUD (opcional)", "HUD icons (optional)")''',
     '''t("iconos del HUD, opcional", "HUD icons, optional")'''),
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''"\\nHay una versi\\u00f3n nueva del port: toca''',
     '''"\\nHay una versi\\u00f3n nueva del port. Toca'''),
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''"\\nThere is a new version of the port: tap''',
     '''"\\nThere is a new version of the port. Tap'''),
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''t("\\nLa tabla (romfs_source.bin) es de otra edici\\u00f3n, no de la ", "\\nThe table (romfs_source.bin) is from another edition, not the ")''',
     '''t("\\nLa tabla romfs_source.bin es de otra edici\\u00f3n, no de la ", "\\nThe table romfs_source.bin is from another edition, not the ")'''),
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''            s.append("\\n").append(t("Dump: ", "Dump: "));
            if (dump != null) s.append(dump.getPath()).append(String.format(Locale.ROOT, " (%.1f GB)\\n", dump.length() / 1e9));
            else s.append(t("no est\\u00e1 (" + src.hint + "): ponlo en la carpeta o elige uno con \\"Elegir dump\\".\\n",
                            "not found (" + src.hint + "): put it in the folder or choose one with \\"Choose dump\\".\\n"));
''',
     '''            s.append("\\n").append(t("Dump ", "Dump "));  // AP_ANDROID_TEXTS
            if (dump != null) s.append(dump.getPath()).append(String.format(Locale.ROOT, ", %.1f GB\\n", dump.length() / 1e9));
            else s.append(t("no est\\u00e1, era " + src.hint + ". Ponlo en la carpeta o elige uno con \\"Elegir dump\\".\\n",
                            "not found, it was " + src.hint + ". Put it in the folder or choose one with \\"Choose dump\\".\\n"));
'''),
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''        s.append(t("Partidas: ", "Saves: ")).append(savesList == null || savesList.length == 0
                ? t("ninguna todav\\u00eda", "none yet") : t("s\\u00ed (user/save)", "yes (user/save)")).append("\\n");
''',
     '''        s.append(savesList == null || savesList.length == 0  // AP_ANDROID_TEXTS
                ? t("Todav\\u00eda no hay partidas guardadas", "No saves yet") : t("Partidas guardadas en user/save", "Saves in user/save")).append("\\n");
'''),
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''        s.append(t("Mods activos: ", "Active mods: ")).append(layers).append(" (").append(modsSub()).append(")\\n");
''',
     '''        s.append(layers).append(t(" mods activos en ", " active mods in ")).append(modsSub()).append("\\n");  // AP_ANDROID_TEXTS
'''),
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''"\\nFaltan datos: toca''',
     '''"\\nFaltan datos. Toca'''),
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''"\\nData missing: tap''',
     '''"\\nData missing. Tap'''),
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''t("\\nFaltan datos: vuelve a copiar la carpeta desde el PC (tools/android/phone_data.ps1).",
                              "\\nData missing: copy the folder from the PC again (tools/android/phone_data.ps1).")''',
     '''t("\\nFaltan datos. Vuelve a copiar la carpeta desde el PC con tools/android/phone_data.ps1.",
                              "\\nData missing. Copy the folder from the PC again with tools/android/phone_data.ps1.")'''),
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''say(t("Instalando el c\\u00f3digo del juego (", "Installing the game code (") + (src.length() >> 20) + " MB)...", false);''',
     '''say(t("Instalando el c\\u00f3digo del juego, ", "Installing the game code, ") + (src.length() >> 20) + " MB...", false);'''),
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''t("No se pudo instalar el c\\u00f3digo del juego: ", "Could not install the game code: ")''',
     '''t("No se pudo instalar el c\\u00f3digo del juego. ", "Could not install the game code. ")'''),
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''t("No se pudo guardar la elecci\\u00f3n: ", "Could not save the choice: ")''',
     '''t("No se pudo guardar la elecci\\u00f3n. ", "Could not save the choice. ")'''),
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''t("No se pudo enviar: ", "Could not send: ")''',
     '''t("No se pudo enviar. ", "Could not send. ")'''),
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''t(" (el final)\\n\\n", " (the end)\\n\\n")''',
     '''t(", el final\\n\\n", ", the end\\n\\n")'''),
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''t("No se pudo abrir el selector de carpetas: ", "Could not open the folder picker: ")''',
     '''t("No se pudo abrir el selector de carpetas. ", "Could not open the folder picker. ")'''),
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''t("No se pudo abrir el selector de archivos: ", "Could not open the file picker: ")''',
     '''t("No se pudo abrir el selector de archivos. ", "Could not open the file picker. ")'''),
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''o de la tarjeta SD (el juego lee rutas normales).\\n"''',
     '''o de la tarjeta SD. El juego lee rutas normales.\\n"'''),
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''or of the SD card (the game reads plain paths).\\n"''',
     '''or of the SD card. The game reads plain paths.\\n"'''),
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''"No se puede leer " + path + ": falta el permiso''',
     '''"No se puede leer " + path + ", falta el permiso'''),
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''"Cannot read " + path + ": all files access''',
     '''"Cannot read " + path + ", all files access'''),
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''            say(t("Ese archivo no es un dump (.xci o .nsp) del juego con el que se recompil\\u00f3", "That file is not a dump (.xci or .nsp) of the game it was recompiled from")  // AP_ANY_CONTAINER
                + (src != null ? " (" + src.hint + ")" : "") + ":\\n" + path, true);
''',
     '''            say(t("Ese archivo no es un dump .xci o .nsp del juego con el que se recompil\\u00f3", "That file is not an .xci or .nsp dump of the game it was recompiled from")  // AP_ANY_CONTAINER
                + (src != null ? ", " + src.hint : "") + ".\\n" + path, true);  // AP_ANDROID_TEXTS
'''),
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''", se puede recompilar en el tel\\u00e9fono: despu\\u00e9s podr\\u00e1s''',
     '''", se puede recompilar en el tel\\u00e9fono. Despu\\u00e9s podr\\u00e1s'''),
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''"recompiled on the phone: then you can switch''',
     '''"recompiled on the phone. Then you can switch'''),
    ('../android/java/io/github/tsukire/launcher/Home.java',
     '''t("Elegir dump (.xci / .nsp)", "Choose dump (.xci / .nsp)")''',
     '''t("Elegir dump .xci o .nsp", "Choose .xci or .nsp dump")'''),
    ('../android/java/io/github/tsukire/launcher/RecompRun.java',
     '''            return t("Falta el permiso de acceso a todos los archivos: en el inicio, \\"Dar permiso\\".",
                     "All files access is missing: on the home screen, \\"Grant access\\".");
''',
     '''            return t("Falta el permiso de acceso a todos los archivos. En el inicio, toca \\"Dar permiso\\".",  // AP_ANDROID_TEXTS
                     "All files access is missing. On the home screen, tap \\"Grant access\\".");
'''),
    ('../android/java/io/github/tsukire/launcher/RecompRun.java',
     '''en la carpeta del port o en data/: usa \\"Elegir prod.keys\\".",''',
     '''en la carpeta del port o en data/. Usa \\"Elegir prod.keys\\".",'''),
    ('../android/java/io/github/tsukire/launcher/RecompRun.java',
     '''in the port folder or in data/: use \\"Choose prod.keys\\".");''',
     '''in the port folder or in data/. Use \\"Choose prod.keys\\".");'''),
    ('../android/java/io/github/tsukire/launcher/RecompRun.java',
     '''"tel\\u00e9fono, y lo calienta: mejor con el cargador puesto.\\n\\n"''',
     '''"tel\\u00e9fono, y lo calienta, as\\u00ed que mejor con el cargador puesto.\\n\\n"'''),
    ('../android/java/io/github/tsukire/launcher/RecompRun.java',
     '''                        + "Si tienes actualizaciones o traducciones en .nsp, ponlas antes en la carpeta updates del port: "
                        + "se aplican al recompilar.\\n\\n"
                        + "Puedes salir de la app: sigue en segundo plano.''',
     '''                        + "Si tienes actualizaciones/parches o traducciones en .nsp, ponlos antes en la carpeta updates del port o "
                        + "el\\u00edgelos con \\"Elegir actualizaci\\u00f3n/parche\\". Se aplican al recompilar.\\n\\n"
                        + "Puedes salir de la app, sigue en segundo plano.'''),
    ('../android/java/io/github/tsukire/launcher/RecompRun.java',
     '''"phone, and warms it up: better with the charger on.\\n\\n"''',
     '''"phone, and warms it up, so better with the charger on.\\n\\n"'''),
    ('../android/java/io/github/tsukire/launcher/RecompRun.java',
     '''                        + "If you have updates or translations as .nsp, put them in the updates folder of the port first: "
                        + "they are applied when recompiling.\\n\\n"
                        + "You can leave the app: it goes on in the background.''',
     '''                        + "If you have updates/patches or translations as .nsp, put them in the updates folder of the port first or "
                        + "choose them with \\"Choose update/patch\\". They are applied when recompiling.\\n\\n"
                        + "You can leave the app, it goes on in the background.'''),
    ('../android/java/io/github/tsukire/launcher/RecompRun.java',
     '''t("Paso ", "Step ") + s.step + "/" + s.steps + ": " + s.stepText''',
     '''t("Paso ", "Step ") + s.step + t(" de ", " of ") + s.steps + "\\n" + s.stepText'''),
    ('../android/java/io/github/tsukire/launcher/RecompRun.java',
     '''            sb.append(String.format(Locale.ROOT, "\\n%s %d:%02d", t("Tiempo", "Time"), secs / 60, secs % 60));
''',
     '''            sb.append(String.format(Locale.ROOT, "\\n%s %d min %02d s", t("Tiempo", "Time"), secs / 60, secs % 60));  // AP_ANDROID_TEXTS
'''),
    ('../android/java/io/github/tsukire/launcher/RecompRun.java',
     '''t("Registro: ", "Log: ")''',
     '''t("Registro en ", "Log in ")'''),
    ('../android/java/io/github/tsukire/launcher/RecompRun.java',
     '''t("Terminado: ya puedes jugar desde el inicio.\\n", "Finished: you can play from the home screen.\\n")''',
     '''t("Terminado. Ya puedes jugar desde el inicio.\\n", "Finished. You can play from the home screen.\\n")'''),
    ('../android/java/io/github/tsukire/launcher/RecompRun.java',
     '''return t("Fall\\u00f3: ", "Failed: ") + s.message;''',
     '''return t("Fall\\u00f3.\\n", "Failed.\\n") + s.message;'''),
    ('../android/java/io/github/tsukire/launcher/RecompRun.java',
     '''t("No hay un selector de archivos: ", "No file picker: ")''',
     '''t("No hay un selector de archivos. ", "No file picker. ")'''),
    ('../android/java/io/github/tsukire/launcher/RecompRun.java',
     '''t("No se pudo usar ese archivo: ", "That file could not be used: ")''',
     '''t("No se pudo usar ese archivo. ", "That file could not be used. ")'''),
    ('../android/java/io/github/tsukire/launcher/RecompService.java',
     '''        state.line(t("Android detuvo la recompilaci\\u00f3n: l\\u00edmite de tiempo de un servicio.", "Android stopped the recompilation: time limit of a service."));
''',
     '''        state.line(t("Android detuvo la recompilaci\\u00f3n por el l\\u00edmite de tiempo de un servicio.", "Android stopped the recompilation, a service's time limit."));  // AP_ANDROID_TEXTS
'''),
    ('../android/java/io/github/tsukire/launcher/RecompService.java',
     '''t("No se pudo anotar la versi\\u00f3n: ", "Could not note the version: ")''',
     '''t("No se pudo anotar la versi\\u00f3n. ", "Could not note the version. ")'''),
    ('../android/java/io/github/tsukire/launcher/RecompService.java',
     '''"Leyendo el dump: tabla del RomFS, exefs y shaders"''',
     '''"Leyendo el dump, la tabla del RomFS, exefs y shaders"'''),
    ('../android/java/io/github/tsukire/launcher/RecompService.java',
     '''        String title = t("Recompilando ", "Recompiling ") + s.step + "/" + s.steps;
        String text = s.stepText + (s.total > 0 ? String.format(Locale.ROOT, ": %d/%d", s.done, s.total) : "");
''',
     '''        String title = t("Recompilando, paso ", "Recompiling, step ") + s.step + t(" de ", " of ") + s.steps;  // AP_ANDROID_TEXTS
        String text = s.stepText + (s.total > 0 ? String.format(Locale.ROOT, t(", %d de %d", ", %d of %d"), s.done, s.total) : "");
'''),
    ('../android/java/io/github/tsukire/launcher/RecompKit.java',
     '''            throw new IOException(String.format(java.util.Locale.ROOT, "not enough space: %d MB needed, %d MB free",
''',
     '''            throw new IOException(String.format(java.util.Locale.ROOT, "not enough space for the recompilation kit, %d MB needed, %d MB free",  // AP_ANDROID_TEXTS
'''),
    ('../android/recomp/phone_recomp.py',
     '''        plan = [(2, "prepare", "reading the dump: RomFS table, exefs and shaders", do_prepare),
''',
     '''        plan = [(2, "prepare", "reading the dump, the RomFS table, exefs and shaders", do_prepare),   # AP_ANDROID_TEXTS
'''),
]

if __name__ == "__main__":
    run(MARK, EDITS, __doc__)
