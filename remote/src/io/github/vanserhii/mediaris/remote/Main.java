package io.github.vanserhii.mediaris.remote;

import android.app.Activity;
import android.content.SharedPreferences;
import android.os.Build;
import android.os.Bundle;
import android.view.KeyEvent;
import android.webkit.JavascriptInterface;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import org.json.JSONException;
import org.json.JSONObject;

/** Пульт Mediaris. Сам находит компьютер в домашней сети, один раз спрашивает разрешение и показывает страницу пульта. */
public class Main extends Activity {
    static final String SEARCH = "file:///android_asset/index.html";
    private WebView web;
    private SharedPreferences memory;
    private volatile int round; // номер поиска: ответы прошлого больше не нужны
    private volatile boolean remote; // на экране пульт, а не поиск

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        memory = getSharedPreferences("remote", MODE_PRIVATE);
        web = new WebView(this);
        web.setBackgroundColor(0xff0d0d14);
        web.setOverScrollMode(WebView.OVER_SCROLL_NEVER);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setTextZoom(100);
        s.setAllowContentAccess(false);
        web.addJavascriptInterface(new Bridge(), "MediarisApp");
        web.setWebViewClient(new WebViewClient() {
            // появился в Android 7, а собираем с описанием Android 6: поэтому без @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                return !request.getUrl().toString().startsWith(link()); // никуда, кроме своего компьютера
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request.isForMainFrame() && remote) search();
            }

            @Override
            public void onReceivedHttpError(WebView view, WebResourceRequest request, WebResourceResponse answer) {
                if (request.isForMainFrame() && remote) { // на компьютере выдали новый код: разрешение нужно снова
                    memory.edit().remove("key").apply();
                    search();
                }
            }
        });
        setContentView(web);
        search();
    }

    private String link() {
        return "http://" + memory.getString("host", "-") + ":" + memory.getInt("port", Net.PORT) + "/" + memory.getString("key", "-") + "/";
    }

    /** Экран поиска. Дальше его страница сама вызывает find(). */
    private void search() {
        runOnUiThread(new Runnable() {
            public void run() {
                remote = false;
                web.loadUrl(SEARCH);
            }
        });
    }

    private void control() {
        runOnUiThread(new Runnable() {
            public void run() {
                round++;
                remote = true;
                web.loadUrl(link());
            }
        });
    }

    private void tell(final String name, final String json) {
        runOnUiThread(new Runnable() {
            public void run() {
                if (!remote) web.evaluateJavascript("window." + name + "&&" + name + "(" + json + ")", null);
            }
        });
    }

    /** Знакомый компьютер: метка совпала, ключ есть. Адрес мог смениться. */
    private boolean known(String host, String json) {
        try {
            JSONObject o = new JSONObject(json);
            if (!memory.contains("key") || !o.getString("id").equals(memory.getString("id", ""))) return false;
            memory.edit().putString("host", host).putInt("port", o.getInt("port")).putString("name", o.getString("name")).commit();
            return true;
        } catch (JSONException e) {
            return false;
        }
    }

    private void look(final int mark, boolean first) {
        if (first && memory.contains("key")) { // сначала прежний адрес: обычно он тот же
            String host = memory.getString("host", ""), json = Net.hello(host, memory.getInt("port", Net.PORT));
            if (mark != round) return;
            if (json != null && known(host, json)) {
                control();
                return;
            }
        }
        Net.find(new Net.Found() {
            public void found(String host, String json) {
                if (mark != round) return;
                if (known(host, json)) {
                    control();
                    return;
                }
                try {
                    tell("found", new JSONObject(json).put("host", host).toString());
                } catch (JSONException e) {
                    return;
                }
            }
        });
        if (mark == round) tell("over", "null");
    }

    private void ask(int mark, String host, int port) {
        try {
            String me = Build.MODEL == null ? "Android" : Build.MODEL;
            String text = Net.ask(host, port, "/pair", new JSONObject().put("name", me).toString());
            JSONObject o = text == null ? new JSONObject().put("state", "lost") : new JSONObject(text);
            String ticket = o.optString("ticket");
            tell("asked", o.toString());
            while (mark == round && o.getString("state").equals("wait")) {
                Thread.sleep(900);
                text = Net.ask(host, port, "/pair/" + ticket, null);
                o = text == null ? new JSONObject().put("state", "lost") : new JSONObject(text);
            }
            if (mark != round) return;
            if (o.getString("state").equals("yes")) {
                memory.edit().putString("id", o.getString("id")).putString("key", o.getString("key")).putString("name", o.getString("name")).putString("host", host).putInt("port", o.getInt("port")).commit();
                control();
            } else tell("asked", o.toString());
        } catch (JSONException e) {
            tell("asked", "{\"state\":\"lost\"}");
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }

    /** То, что может попросить страница. Вызывается не из главного потока. */
    class Bridge {
        @JavascriptInterface
        public void find(final boolean first) {
            final int mark = ++round;
            new Thread(new Runnable() {
                public void run() { look(mark, first); }
            }).start();
        }

        @JavascriptInterface
        public void pair(final String host, final int port) {
            if (remote) return;
            final int mark = ++round;
            new Thread(new Runnable() {
                public void run() { ask(mark, host, port); }
            }).start();
        }

        /** Адрес, который набрали руками. */
        @JavascriptInterface
        public void check(final String host) {
            if (remote) return;
            final int mark = ++round;
            new Thread(new Runnable() {
                public void run() {
                    String json = Net.hello(host, Net.PORT);
                    if (mark != round) return;
                    if (json == null) tell("over", "null");
                    else if (known(host, json)) control();
                    else ask(mark, host, Net.PORT);
                }
            }).start();
        }

        @JavascriptInterface
        public String name() {
            return memory.contains("key") ? memory.getString("name", "") : "";
        }

        /** Компьютер перестал отвечать: он мог получить другой адрес. */
        @JavascriptInterface
        public void lost() {
            if (remote) search();
        }

        @JavascriptInterface
        public void other() {
            memory.edit().clear().commit();
            search();
        }
    }

    /** Кнопки громкости телефона меняют громкость на компьютере. */
    @Override
    public boolean dispatchKeyEvent(KeyEvent e) {
        int code = e.getKeyCode();
        if (!remote || code != KeyEvent.KEYCODE_VOLUME_UP && code != KeyEvent.KEYCODE_VOLUME_DOWN) return super.dispatchKeyEvent(e);
        if (e.getAction() == KeyEvent.ACTION_DOWN) web.evaluateJavascript("window.louder&&louder(" + (code == KeyEvent.KEYCODE_VOLUME_UP ? 4 : -4) + ")", null);
        return true;
    }

    @Override
    protected void onResume() {
        super.onResume();
        web.onResume();
        web.resumeTimers();
    }

    @Override
    protected void onPause() {
        web.onPause();
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        round++;
        web.destroy();
        super.onDestroy();
    }
}
