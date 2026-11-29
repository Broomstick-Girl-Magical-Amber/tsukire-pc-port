// Screenshot of the game's picture (the touch menu's camera button: touch_menu_tsuki.cpp -> plat::screenshot in
// platform_android.cpp, which calls capture() through JNI).
//
// The window is copied by the system itself (PixelCopy: what the screen shows, whatever the GPU or the game's renderer
// does), the picture is cut out of it (the bars at the sides of a phone wider than 16:9 are left out; the touch buttons
// are hidden by the game while it is copied), saved as a PNG in Pictures/Tsukihime (MediaStore: it shows in the
// gallery and needs no permission) and a toast says so. Texts in Spanish or English by the phone's language.
package io.github.tsukire.launcher;

import android.app.Activity;
import android.content.ContentResolver;
import android.content.ContentValues;
import android.graphics.Bitmap;
import android.net.Uri;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.provider.MediaStore;
import android.util.Log;
import android.view.PixelCopy;
import android.widget.Toast;

import java.io.OutputStream;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;

public final class Screenshot {
    private static final String TAG = "tsuki-screenshot";
    private static final String FOLDER = "Tsukihime";
    private static boolean busy;  // one at a time (main thread and the native caller: guarded by the class lock)

    private Screenshot() {}

    private static boolean spanish() {
        return "es".equals(Locale.getDefault().getLanguage());
    }

    private static void toast(final Activity activity, final String es, final String en) {
        new Handler(Looper.getMainLooper()).post(new Runnable() {
            @Override
            public void run() {
                try {
                    Toast.makeText(activity.getApplicationContext(), spanish() ? es : en, Toast.LENGTH_SHORT).show();
                } catch (RuntimeException e) {
                    Log.w(TAG, "toast: " + e);
                }
            }
        });
    }

    private static synchronized boolean begin() {
        if (busy) return false;
        busy = true;
        return true;
    }

    private static synchronized void end() {
        busy = false;
    }

    /**
     * Copies the window, cuts the picture out of it and saves it. Called from native code, on any thread.
     *
     * @param destW, destH the size of the copy (the window's buffer, landscape: the long side is the width)
     * @param fx, fy, fw, fh the picture as a fraction of the window (0..1), as the game's present pass lays it out
     */
    public static void capture(final Activity activity, int destW, int destH, final float fx, final float fy, final float fw,
                               final float fh) {
        if (!begin()) return;
        try {
            if (destW < 16 || destH < 16 || destW > 8192 || destH > 8192) throw new IllegalArgumentException("size");
            final Bitmap full = Bitmap.createBitmap(destW, destH, Bitmap.Config.ARGB_8888);
            PixelCopy.request(activity.getWindow(), null, full, new PixelCopy.OnPixelCopyFinishedListener() {
                @Override
                public void onPixelCopyFinished(final int result) {
                    // the PNG is made off the main thread
                    new Thread(new Runnable() {
                        @Override
                        public void run() {
                            try {
                                if (result != PixelCopy.SUCCESS) throw new IllegalStateException("PixelCopy " + result);
                                save(activity, full, fx, fy, fw, fh);
                                toast(activity, "Captura de pantalla guardada", "Screenshot saved");
                            } catch (Throwable e) {
                                Log.e(TAG, "not saved", e);
                                toast(activity, "No se pudo guardar la captura", "Could not save the screenshot");
                            } finally {
                                full.recycle();
                                end();
                            }
                        }
                    }, "tsuki-screenshot").start();
                }
            }, new Handler(Looper.getMainLooper()));
        } catch (Throwable e) {  // no backing surface, no memory...
            Log.e(TAG, "not taken", e);
            toast(activity, "No se pudo guardar la captura", "Could not save the screenshot");
            end();
        }
    }

    private static void save(Activity activity, Bitmap full, float fx, float fy, float fw, float fh) throws Exception {
        final int w = full.getWidth(), h = full.getHeight();
        int x = Math.max(0, Math.min(w - 1, Math.round(fx * w)));
        int y = Math.max(0, Math.min(h - 1, Math.round(fy * h)));
        int cw = Math.max(1, Math.min(w - x, Math.round(fw * w)));
        int ch = Math.max(1, Math.min(h - y, Math.round(fh * h)));
        Bitmap pic = Bitmap.createBitmap(full, x, y, cw, ch);
        try {
            String name = "Tsukihime_" + new SimpleDateFormat("yyyy-MM-dd_HH-mm-ss", Locale.US).format(new Date()) + ".png";
            ContentResolver resolver = activity.getContentResolver();
            ContentValues v = new ContentValues();
            v.put(MediaStore.Images.Media.DISPLAY_NAME, name);
            v.put(MediaStore.Images.Media.MIME_TYPE, "image/png");
            v.put(MediaStore.Images.Media.RELATIVE_PATH, Environment.DIRECTORY_PICTURES + "/" + FOLDER);
            v.put(MediaStore.Images.Media.IS_PENDING, 1);
            Uri uri = resolver.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, v);
            if (uri == null) throw new IllegalStateException("MediaStore gave no uri");
            boolean ok = false;
            try {
                OutputStream out = resolver.openOutputStream(uri);
                if (out == null) throw new IllegalStateException("no output stream");
                try {
                    ok = pic.compress(Bitmap.CompressFormat.PNG, 100, out);
                } finally {
                    out.close();
                }
                if (!ok) throw new IllegalStateException("PNG not written");
                v.clear();
                v.put(MediaStore.Images.Media.IS_PENDING, 0);
                resolver.update(uri, v, null, null);
                Log.i(TAG, "saved " + FOLDER + "/" + name + " (" + cw + "x" + ch + ")");
            } finally {
                if (!ok) resolver.delete(uri, null, null);  // no half-written file in the gallery
            }
        } finally {
            if (pic != full) pic.recycle();
        }
    }
}
