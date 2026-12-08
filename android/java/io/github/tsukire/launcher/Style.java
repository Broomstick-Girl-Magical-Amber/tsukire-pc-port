package io.github.tsukire.launcher;

// The look of the launcher's screens (Home, RecompRun; AP_ANDROID_STYLE, tools/patches/apply_android_style.py): a night
// sky gradient, rounded buttons with the main one in moon blue, the state in a card, the title as name, subtitle and
// edition. Only views; what the screens say and do is theirs.

import android.content.Context;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.GradientDrawable;
import android.text.SpannableStringBuilder;
import android.text.Spanned;
import android.text.style.ForegroundColorSpan;
import android.text.style.RelativeSizeSpan;
import android.text.style.StyleSpan;
import android.widget.Button;
import android.widget.TextView;

final class Style {
    static final int TEXT = Color.rgb(232, 236, 248);
    static final int DIM = Color.rgb(150, 160, 192);
    static final int ACCENT = Color.rgb(122, 162, 255);
    static final int WARN = Color.rgb(255, 184, 128);
    static final int INK = Color.rgb(10, 14, 32);

    private Style() {}

    static int dp(Context c, float v) { return (int) (v * c.getResources().getDisplayMetrics().density + 0.5f); }

    static GradientDrawable round(int fill, int stroke, float radius, Context c) {
        GradientDrawable g = new GradientDrawable();
        g.setShape(GradientDrawable.RECTANGLE);
        g.setColor(fill);
        g.setCornerRadius(dp(c, radius));
        if (stroke != 0) g.setStroke(dp(c, 1), stroke);
        return g;
    }

    static Drawable background() {
        return new GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM,
                                    new int[] {Color.rgb(8, 11, 28), Color.rgb(16, 21, 52), Color.rgb(30, 28, 70)});
    }

    // A button that fades when disabled (a custom background has no disabled look of its own).
    static Button button(Context c) {
        Button b = new Button(c) {
            @Override
            public void setEnabled(boolean on) {
                super.setEnabled(on);
                setAlpha(on ? 1f : 0.38f);
            }
        };
        b.setBackground(round(Color.argb(34, 255, 255, 255), Color.argb(46, 255, 255, 255), 14, c));
        b.setTextColor(TEXT);
        b.setTextSize(15);
        b.setMinHeight(dp(c, 50));
        b.setPadding(dp(c, 16), dp(c, 10), dp(c, 16), dp(c, 10));
        b.setStateListAnimator(null);   // no raised shadow under a flat button
        return b;
    }

    // The main action: filled moon blue, bold.
    static void primary(Button b) {
        Context c = b.getContext();
        b.setBackground(round(ACCENT, 0, 14, c));
        b.setTextColor(INK);
        b.setTypeface(Typeface.DEFAULT_BOLD);
        b.setTextSize(17);
        b.setMinHeight(dp(c, 58));
    }

    // The state: plain text in a soft card.
    static void card(TextView t) {
        Context c = t.getContext();
        t.setTypeface(Typeface.DEFAULT);
        t.setTextSize(15);
        t.setLineSpacing(0, 1.2f);
        t.setBackground(round(Color.argb(22, 255, 255, 255), Color.argb(30, 255, 255, 255), 16, c));
        t.setPadding(dp(c, 16), dp(c, 14), dp(c, 16), dp(c, 14));
    }

    // The log: small monospace in a darker card.
    static void logCard(TextView t) {
        Context c = t.getContext();
        t.setTypeface(Typeface.MONOSPACE);
        t.setTextColor(DIM);
        t.setBackground(round(Color.argb(90, 0, 0, 0), 0, 12, c));
        t.setPadding(dp(c, 12), dp(c, 10), dp(c, 12), dp(c, 10));
    }

    static void title(TextView t) {
        t.setTextColor(TEXT);
        t.setTypeface(Typeface.create(Typeface.SERIF, Typeface.BOLD));
        t.setTextSize(24);
        t.setPadding(0, 0, 0, dp(t.getContext(), 16));
    }

    // "Tsukihime", the subtitle small and dim, the edition in moon blue.
    static CharSequence heading(String name, String sub, String edition) {
        SpannableStringBuilder s = new SpannableStringBuilder(name);
        int a = s.length();
        s.append("\n").append(sub);
        s.setSpan(new RelativeSizeSpan(0.55f), a, s.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        s.setSpan(new ForegroundColorSpan(DIM), a, s.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        s.setSpan(new StyleSpan(Typeface.ITALIC), a, s.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        if (edition != null) {
            int b = s.length();
            s.append("\n").append(edition);
            s.setSpan(new RelativeSizeSpan(0.6f), b, s.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
            s.setSpan(new ForegroundColorSpan(ACCENT), b, s.length(), Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        }
        return s;
    }

}
