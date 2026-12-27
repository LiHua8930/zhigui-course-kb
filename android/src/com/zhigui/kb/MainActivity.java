package com.zhigui.kb;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.DialogInterface;
import android.content.SharedPreferences;
import android.os.Bundle;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.WebChromeClient;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import java.io.BufferedReader;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStreamReader;
import java.io.OutputStreamWriter;
import java.io.PrintWriter;
import java.io.StringWriter;

/**
 * 知轨课程知识库 · Android 客户端。
 *
 * <p>默认加载内置离线页面（assets/index.html），安装后无需联网即可演示；
 * 也可在右上角「服务器」中填写服务地址，切换为连接云端/局域网的完整功能版本。
 *
 * <p>启动过程整体做了异常兜底：一旦出错不再静默闪退，而是把堆栈直接显示在页面上，
 * 方便定位不同 ROM（尤其华为/荣耀）上的兼容问题。
 */
public class MainActivity extends Activity {

    /** 默认服务器地址，点「恢复默认」时使用。 */
    private static final String DEFAULT_SERVER = "http://8.138.43.192:8018";
    /** 上次启动失败时写入的堆栈文件名。 */
    private static final String CRASH_FILE = "last_crash.txt";

    private WebView web;
    private SharedPreferences prefs;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        installCrashHandler(this);
        try {
            prefs = getSharedPreferences("zhigui", MODE_PRIVATE);
            buildUi();
            loadStart();
        } catch (Throwable error) {
            showErrorScreen(error);
            return;
        }
        String lastCrash = readCrash(this);
        if (lastCrash != null && lastCrash.length() > 0) {
            showCrashDialog(lastCrash);
        }
    }

    private void buildUi() {
        FrameLayout root = new FrameLayout(this);
        web = new WebView(this);
        web.setLayoutParams(new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.MATCH_PARENT));
        root.addView(web);

        Button gear = new Button(this);
        gear.setText("服务器");
        gear.setAlpha(0.9f);
        FrameLayout.LayoutParams lp = new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT,
                ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.gravity = Gravity.TOP | Gravity.END;
        lp.topMargin = 28;
        lp.rightMargin = 14;
        gear.setLayoutParams(lp);
        gear.setOnClickListener(new ServerButtonClick(this));
        root.addView(gear);

        setContentView(root);

        WebSettings settings = web.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(true);
        settings.setAllowContentAccess(true);
        settings.setLoadWithOverviewMode(true);
        settings.setUseWideViewPort(true);
        web.setWebViewClient(new WebViewClient());
        web.setWebChromeClient(new WebChromeClient());
    }

    private void loadStart() {
        String url = prefs.getString("server", "");
        if (url != null && url.length() > 0) {
            web.loadUrl(url);
        } else {
            web.loadUrl("file:///android_asset/index.html");
        }
    }

    private void showServerDialog() {
        final EditText input = new EditText(this);
        input.setInputType(InputType.TYPE_TEXT_VARIATION_URI);
        input.setHint(R.string.server_hint);
        input.setText(prefs.getString("server", ""));

        LinearLayout box = new LinearLayout(this);
        box.setPadding(44, 24, 44, 0);
        box.addView(input, new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT,
                ViewGroup.LayoutParams.WRAP_CONTENT));

        new AlertDialog.Builder(this)
                .setTitle(R.string.server_title)
                .setMessage(R.string.server_message)
                .setView(box)
                .setPositiveButton("保存并加载", new SaveServerClick(this, input))
                .setNeutralButton("恢复默认", new DefaultServerClick(this))
                .setNegativeButton("取消", null)
                .show();
    }

    @Override
    public void onBackPressed() {
        if (web != null && web.canGoBack()) {
            web.goBack();
        } else {
            super.onBackPressed();
        }
    }

    // ---------------- 诊断与兜底 ----------------

    private void showErrorScreen(Throwable error) {
        String detail = stackOf(error);
        writeCrash(this, detail);
        ScrollView scroll = new ScrollView(this);
        TextView view = new TextView(this);
        view.setText("应用启动失败，请把下面的信息截图反馈：\n\n" + detail);
        view.setTextSize(12);
        view.setPadding(32, 48, 32, 48);
        scroll.addView(view);
        setContentView(scroll);
    }

    private void showCrashDialog(final String detail) {
        String shown = detail.length() > 1200 ? detail.substring(0, 1200) + "\n…" : detail;
        new AlertDialog.Builder(this)
                .setTitle("上次启动发生错误")
                .setMessage(shown)
                .setPositiveButton("知道了", new DismissCrashClick(this))
                .setNeutralButton("复制信息", new CopyCrashClick(this, detail))
                .show();
    }

    private static String stackOf(Throwable error) {
        StringWriter buffer = new StringWriter();
        PrintWriter writer = new PrintWriter(buffer);
        error.printStackTrace(writer);
        writer.flush();
        return buffer.toString();
    }

    private static File crashFile(Context context) {
        return new File(context.getFilesDir(), CRASH_FILE);
    }

    private static void writeCrash(Context context, String text) {
        try {
            FileOutputStream out = new FileOutputStream(crashFile(context));
            OutputStreamWriter writer = new OutputStreamWriter(out, "UTF-8");
            writer.write(text);
            writer.close();
        } catch (Throwable ignored) {
            // 诊断信息写入失败时不影响主流程。
        }
    }

    private static String readCrash(Context context) {
        File file = crashFile(context);
        if (!file.exists()) {
            return null;
        }
        StringBuilder builder = new StringBuilder();
        try {
            BufferedReader reader = new BufferedReader(
                    new InputStreamReader(new FileInputStream(file), "UTF-8"));
            String line;
            while ((line = reader.readLine()) != null) {
                builder.append(line).append('\n');
            }
            reader.close();
        } catch (Throwable ignored) {
            return null;
        }
        return builder.toString();
    }

    private static void clearCrash(Context context) {
        File file = crashFile(context);
        if (file.exists()) {
            file.delete();
        }
    }

    private static void installCrashHandler(final Context context) {
        Thread.UncaughtExceptionHandler previous = Thread.getDefaultUncaughtExceptionHandler();
        Thread.setDefaultUncaughtExceptionHandler(new CrashHandler(context, previous));
    }

    // ---------------- 内部类（统一用命名静态嵌套类，规避 d8 对匿名类的解析缺陷） ----------------

    /** 右上角「服务器」按钮。 */
    private static final class ServerButtonClick implements View.OnClickListener {
        private final MainActivity activity;

        ServerButtonClick(MainActivity activity) {
            this.activity = activity;
        }

        @Override
        public void onClick(View v) {
            activity.showServerDialog();
        }
    }

    /** 保存服务器地址并重新加载。 */
    private static final class SaveServerClick implements DialogInterface.OnClickListener {
        private final MainActivity activity;
        private final EditText input;

        SaveServerClick(MainActivity activity, EditText input) {
            this.activity = activity;
            this.input = input;
        }

        @Override
        public void onClick(DialogInterface dialog, int which) {
            String value = input.getText().toString().trim();
            activity.prefs.edit().putString("server", value).apply();
            activity.loadStart();
        }
    }

    /** 恢复默认服务器地址。 */
    private static final class DefaultServerClick implements DialogInterface.OnClickListener {
        private final MainActivity activity;

        DefaultServerClick(MainActivity activity) {
            this.activity = activity;
        }

        @Override
        public void onClick(DialogInterface dialog, int which) {
            activity.prefs.edit().putString("server", DEFAULT_SERVER).apply();
            activity.loadStart();
        }
    }

    /** 关闭崩溃提示并清除记录。 */
    private static final class DismissCrashClick implements DialogInterface.OnClickListener {
        private final MainActivity activity;

        DismissCrashClick(MainActivity activity) {
            this.activity = activity;
        }

        @Override
        public void onClick(DialogInterface dialog, int which) {
            clearCrash(activity);
        }
    }

    /** 复制崩溃信息到剪贴板。 */
    private static final class CopyCrashClick implements DialogInterface.OnClickListener {
        private final MainActivity activity;
        private final String detail;

        CopyCrashClick(MainActivity activity, String detail) {
            this.activity = activity;
            this.detail = detail;
        }

        @Override
        public void onClick(DialogInterface dialog, int which) {
            ClipboardManager manager =
                    (ClipboardManager) activity.getSystemService(Context.CLIPBOARD_SERVICE);
            if (manager != null) {
                manager.setPrimaryClip(ClipData.newPlainText("zhigui-crash", detail));
            }
        }
    }

    /** 未捕获异常处理器：把堆栈落盘，便于下次启动排查。 */
    private static final class CrashHandler implements Thread.UncaughtExceptionHandler {
        private final Context context;
        private final Thread.UncaughtExceptionHandler previous;

        CrashHandler(Context context, Thread.UncaughtExceptionHandler previous) {
            this.context = context;
            this.previous = previous;
        }

        @Override
        public void uncaughtException(Thread thread, Throwable error) {
            writeCrash(context, stackOf(error));
            if (previous != null) {
                previous.uncaughtException(thread, error);
            }
        }
    }
}
