package org.bleremote;

import android.app.Activity;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Typeface;
import android.os.Build;
import android.text.Layout;
import android.text.StaticLayout;
import android.text.TextPaint;
import android.view.WindowManager;
import java.io.File;
import java.io.FileOutputStream;

/**
 * Draws text with Android's own text engine into a PNG that Kivy shows: colour emoji and correct Arabic shaping
 * (Kivy's text renderer has no emoji font). Also lets the window extend under a camera cut-out.
 */
public class TextRender {
    static int parse(String hex, int def) {
        try { return Color.parseColor(hex); } catch (Exception e) { return def; }
    }

    /** Returns "" on success, otherwise a short error text. Font size shrinks until the text fits in w x h. */
    public static String render(String text, int w, int h, float sizePx, String colorHex, String align, String fontPath, String out) {
        try {
            if (w < 4 || h < 4) return "size";
            TextPaint p = new TextPaint(TextPaint.ANTI_ALIAS_FLAG);
            p.setColor(parse(colorHex, Color.WHITE));
            if (fontPath != null && fontPath.length() > 0 && new File(fontPath).isFile()) {
                try { p.setTypeface(Typeface.createFromFile(fontPath)); } catch (Exception e) { }
            }
            boolean rtl = false;
            for (int i = 0; i < text.length(); i++) {
                char c = text.charAt(i);
                if (c >= 0x0600 && c <= 0x06FF) { rtl = true; break; }
            }
            Layout.Alignment al = Layout.Alignment.ALIGN_CENTER;
            if ("right".equals(align)) al = rtl ? Layout.Alignment.ALIGN_NORMAL : Layout.Alignment.ALIGN_OPPOSITE;
            else if ("left".equals(align)) al = rtl ? Layout.Alignment.ALIGN_OPPOSITE : Layout.Alignment.ALIGN_NORMAL;
            int pad = Math.max(2, (int) (w * 0.02f));
            int inner = Math.max(1, w - 2 * pad);
            float size = Math.max(6f, sizePx);
            StaticLayout lay = null;
            for (int i = 0; i < 40; i++) {
                p.setTextSize(size);
                lay = new StaticLayout(text, p, inner, al, 1.0f, 0.0f, false);
                if (lay.getHeight() <= h - 2 * pad || size <= 8f) break;
                size = size * 0.92f;
            }
            Bitmap bmp = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888);
            Canvas cv = new Canvas(bmp);
            cv.translate((float) pad, Math.max(0f, (h - lay.getHeight()) / 2f));
            lay.draw(cv);
            FileOutputStream fo = new FileOutputStream(out);
            bmp.compress(Bitmap.CompressFormat.PNG, 100, fo);
            fo.close();
            bmp.recycle();
            return "";
        } catch (Throwable e) {
            return String.valueOf(e);
        }
    }

    /** Lets the app window cover the area around a camera hole (Android 9+). */
    public static void cutout(final Activity a) {
        a.runOnUiThread(new Runnable() {
            public void run() {
                try {
                    if (Build.VERSION.SDK_INT >= 28) {
                        WindowManager.LayoutParams lp = a.getWindow().getAttributes();
                        lp.layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES;
                        a.getWindow().setAttributes(lp);
                    }
                } catch (Throwable e) { }
            }
        });
    }
}
