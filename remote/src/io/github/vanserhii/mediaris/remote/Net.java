package io.github.vanserhii.mediaris.remote;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.HttpURLConnection;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.InterfaceAddress;
import java.net.NetworkInterface;
import java.net.Proxy;
import java.net.Socket;
import java.net.SocketTimeoutException;
import java.net.URL;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

/** Поиск компьютера с Mediaris в домашней сети. Ничего от Android здесь нет, поэтому проверяется и на обычной Java. */
class Net {
    static final int PORT = 8765;
    static final byte[] CALL = "mediaris?".getBytes();

    interface Found {
        /** Ответ компьютера строкой JSON и адрес, с которого он пришёл. */
        void found(String host, String json);
    }

    /** Свои адреса в домашней сети. */
    static List<InterfaceAddress> mine() {
        List<InterfaceAddress> out = new ArrayList<InterfaceAddress>();
        try {
            for (NetworkInterface n : Collections.list(NetworkInterface.getNetworkInterfaces())) {
                if (!n.isUp() || n.isLoopback() || n.isPointToPoint() || n.getName().matches(".*(rmnet|ccmni|pdp|clat|tun|ppp).*")) continue; // мобильный интернет и VPN не трогаем
                for (InterfaceAddress a : n.getInterfaceAddresses())
                    if (a.getAddress() instanceof Inet4Address && a.getAddress().isSiteLocalAddress()) out.add(a);
            }
        } catch (IOException e) {
            return out;
        }
        return out;
    }

    /** Ищет двумя путями сразу: спрашивает всю сеть и стучится по соседним адресам. Возвращается, когда проверено всё. */
    static void find(final Found tell) {
        final Set<String> seen = Collections.synchronizedSet(new HashSet<String>());
        final List<InterfaceAddress> own = mine();
        ExecutorService pool = Executors.newFixedThreadPool(48);
        pool.execute(new Runnable() {
            public void run() { shout(own, seen, tell); }
        });
        for (InterfaceAddress a : own) {
            byte[] raw = a.getAddress().getAddress();
            for (int i = 1; i < 255; i++) {
                if (i == (raw[3] & 255)) continue;
                final String host = (raw[0] & 255) + "." + (raw[1] & 255) + "." + (raw[2] & 255) + "." + i;
                pool.execute(new Runnable() {
                    public void run() {
                        if (seen.contains(host) || !open(host, PORT, 450)) return;
                        String json = hello(host, PORT);
                        if (json != null && seen.add(host)) tell.found(host, json);
                    }
                });
            }
        }
        pool.shutdown();
        try {
            pool.awaitTermination(12, TimeUnit.SECONDS);
        } catch (InterruptedException e) {
            pool.shutdownNow();
        }
    }

    private static void shout(List<InterfaceAddress> own, Set<String> seen, Found tell) {
        DatagramSocket s = null;
        try {
            s = new DatagramSocket();
            s.setBroadcast(true);
            s.setSoTimeout(350);
            for (int round = 0; round < 4; round++) {
                List<InetAddress> goals = new ArrayList<InetAddress>();
                goals.add(InetAddress.getByAddress(new byte[]{-1, -1, -1, -1}));
                for (InterfaceAddress a : own) if (a.getBroadcast() != null) goals.add(a.getBroadcast());
                for (InetAddress goal : goals) {
                    try {
                        s.send(new DatagramPacket(CALL, CALL.length, goal, PORT));
                    } catch (IOException e) {
                        continue; // по этому пути сеть не пускает, есть другие
                    }
                }
                long end = System.nanoTime() + 700000000L;
                while (System.nanoTime() < end) {
                    DatagramPacket p = new DatagramPacket(new byte[1024], 1024);
                    try {
                        s.receive(p);
                    } catch (SocketTimeoutException e) {
                        continue;
                    }
                    String host = p.getAddress().getHostAddress(), json = new String(p.getData(), 0, p.getLength(), "UTF-8");
                    if (json.contains("\"mediaris\"") && seen.add(host)) tell.found(host, json);
                }
            }
        } catch (IOException e) {
            return;
        } finally {
            if (s != null) s.close();
        }
    }

    static boolean open(String host, int port, int wait) {
        Socket s = new Socket(Proxy.NO_PROXY);
        try {
            s.connect(new InetSocketAddress(host, port), wait);
            return true;
        } catch (IOException e) {
            return false;
        } finally {
            try {
                s.close();
            } catch (IOException e) {
                host = null;
            }
        }
    }

    /** Кто там? null - это не Mediaris. */
    static String hello(String host, int port) {
        String text = ask(host, port, "/hello", null);
        return text != null && text.contains("\"mediaris\"") ? text : null;
    }

    static String ask(String host, int port, String path, String body) {
        HttpURLConnection c = null;
        try {
            c = (HttpURLConnection) new URL("http", host, port, path).openConnection(Proxy.NO_PROXY);
            c.setConnectTimeout(1500);
            c.setReadTimeout(7000);
            c.setInstanceFollowRedirects(false);
            c.setRequestProperty("X-Mediaris", "1");
            if (body != null) {
                c.setDoOutput(true);
                byte[] raw = body.getBytes("UTF-8");
                c.setFixedLengthStreamingMode(raw.length);
                c.getOutputStream().write(raw);
            }
            if (c.getResponseCode() != 200) return null;
            InputStream in = c.getInputStream();
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] part = new byte[2048];
            for (int n; (n = in.read(part)) > 0 && out.size() < 65536; ) out.write(part, 0, n);
            return out.toString("UTF-8");
        } catch (IOException e) {
            return null;
        } finally {
            if (c != null) c.disconnect();
        }
    }
}
