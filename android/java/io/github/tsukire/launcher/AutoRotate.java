// The launcher's screens turn with the phone (the manifest: fullUser, which follows the phone's own rotation lock, and
// configChanges, so a turn does not restart the screen and what it is doing). Their interface is one vertical column
// built in code: the title, the buttons, then what they show. Upright it stays that way; sideways there is not height
// for all of it, so the title and the buttons go to a column on the left (it scrolls if they do not fit) and the rest
// to the right, each view with its own layout as built. The game itself stays landscape (its own activity).
//   in buildViews:            AutoRotate.attach(this, page);   instead of setContentView(page)
//   onConfigurationChanged:   AutoRotate.changed(this);
package io.github.tsukire.launcher;

import android.app.Activity;
import android.content.res.Configuration;
import android.graphics.drawable.Drawable;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;

import java.util.ArrayList;
import java.util.List;

final class AutoRotate {
    final Activity activity;
    final LinearLayout page;                 // the column as built (the root upright)
    final List<View> views = new ArrayList<>();
    final List<ViewGroup.LayoutParams> params = new ArrayList<>();
    int shown = -1;                          // the orientation laid out last

    private AutoRotate(Activity a, LinearLayout page) {
        activity = a;
        this.page = page;
        for (int i = 0; i < page.getChildCount(); i++) {
            views.add(page.getChildAt(i));
            params.add(page.getChildAt(i).getLayoutParams());
        }
    }

    static void attach(Activity a, LinearLayout page) {
        AutoRotate r = new AutoRotate(a, page);
        a.getWindow().getDecorView().setTag(r);
        r.layout();
    }

    static void changed(Activity a) {
        Object r = a.getWindow().getDecorView().getTag();
        if (r instanceof AutoRotate) ((AutoRotate) r).layout();
    }

    static void detach(View v) {
        if (v.getParent() instanceof ViewGroup) ((ViewGroup) v.getParent()).removeView(v);
    }

    void layout() {
        int o = activity.getResources().getConfiguration().orientation;
        if (o == shown) return;
        shown = o;
        for (View v : views) detach(v);
        detach(page);
        if (o != Configuration.ORIENTATION_LANDSCAPE) {
            for (int i = 0; i < views.size(); i++) page.addView(views.get(i), params.get(i));
            activity.setContentView(page);
            return;
        }
        LinearLayout root = new LinearLayout(activity);
        root.setOrientation(LinearLayout.HORIZONTAL);
        Drawable bg = page.getBackground();
        if (bg != null) root.setBackground(bg.getConstantState() != null ? bg.getConstantState().newDrawable() : bg);
        root.setPadding(page.getPaddingLeft(), page.getPaddingTop(), page.getPaddingRight(), page.getPaddingBottom());
        LinearLayout left = new LinearLayout(activity), right = new LinearLayout(activity);
        left.setOrientation(LinearLayout.VERTICAL);
        right.setOrientation(LinearLayout.VERTICAL);
        int gap = (int) (16 * activity.getResources().getDisplayMetrics().density + 0.5f);
        right.setPadding(gap, 0, 0, 0);
        for (int i = 0; i < views.size(); i++) {
            View v = views.get(i);
            boolean side = i == 0 || v instanceof Button;   // the title and the buttons
            (side ? left : right).addView(v, params.get(i));
        }
        ScrollView scroll = new ScrollView(activity);
        scroll.addView(left, new ViewGroup.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT));
        root.addView(scroll, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.MATCH_PARENT, 0.42f));
        root.addView(right, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.MATCH_PARENT, 0.58f));
        activity.setContentView(root);
    }
}
