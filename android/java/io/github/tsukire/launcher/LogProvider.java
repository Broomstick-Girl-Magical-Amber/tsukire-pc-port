// Gives other apps (mail, chat, Drive...) the files the launcher shares with "Send": a read-only copy in
// <cache>/share/<name> (Home.java copies nx.log there first, so what is sent does not change while the game writes).
// Android does not let an app hand out plain paths to others; a content:// address of its own provider, with a read
// permission for that one address, is the way. Not exported: only the app that receives the share can read it.
package io.github.tsukire.launcher;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;

import java.io.File;
import java.io.FileNotFoundException;
import java.util.ArrayList;
import java.util.List;

public class LogProvider extends ContentProvider {
    static File dir(android.content.Context ctx) { return new File(ctx.getCacheDir(), "share"); }

    // content://<package>.logs/<name> for a file of <cache>/share
    static Uri uri(android.content.Context ctx, String name) {
        return Uri.parse("content://" + ctx.getPackageName() + ".logs/" + Uri.encode(name));
    }

    File file(Uri u) throws FileNotFoundException {
        String name = u.getLastPathSegment();
        if (name == null || name.isEmpty() || name.contains("/") || name.startsWith("."))
            throw new FileNotFoundException(String.valueOf(u));
        File f = new File(dir(getContext()), name);
        if (!f.isFile()) throw new FileNotFoundException(f.getPath());
        return f;
    }

    @Override
    public boolean onCreate() { return true; }

    @Override
    public String getType(Uri u) { return "text/plain"; }

    @Override
    public ParcelFileDescriptor openFile(Uri u, String mode) throws FileNotFoundException {
        if (mode != null && !mode.equals("r")) throw new FileNotFoundException("read only");
        return ParcelFileDescriptor.open(file(u), ParcelFileDescriptor.MODE_READ_ONLY);
    }

    // Name and size, which the receiving apps ask for (to show the attachment).
    @Override
    public Cursor query(Uri u, String[] projection, String selection, String[] args, String sort) {
        File f;
        try {
            f = file(u);
        } catch (FileNotFoundException e) {
            return null;
        }
        String[] cols = projection != null ? projection : new String[] {OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE};
        List<String> names = new ArrayList<>();
        List<Object> values = new ArrayList<>();
        for (String c : cols) {
            if (OpenableColumns.DISPLAY_NAME.equals(c)) { names.add(c); values.add(f.getName()); }
            else if (OpenableColumns.SIZE.equals(c)) { names.add(c); values.add(f.length()); }
        }
        MatrixCursor m = new MatrixCursor(names.toArray(new String[0]), 1);
        m.addRow(values.toArray());
        return m;
    }

    @Override
    public Uri insert(Uri u, ContentValues v) { throw new UnsupportedOperationException("read only"); }

    @Override
    public int delete(Uri u, String s, String[] a) { throw new UnsupportedOperationException("read only"); }

    @Override
    public int update(Uri u, ContentValues v, String s, String[] a) { throw new UnsupportedOperationException("read only"); }
}
