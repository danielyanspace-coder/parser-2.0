package ru.autoclick.repeater;

import android.accessibilityservice.AccessibilityService;
import android.accessibilityservice.GestureDescription;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.graphics.Path;
import android.graphics.Rect;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.view.accessibility.AccessibilityEvent;
import android.view.accessibility.AccessibilityNodeInfo;

import java.util.ArrayList;
import java.util.List;

public class ClickerService extends AccessibilityService {

    public static final String TEXT_REPEAT = "Повторить";
    public static final String TEXT_SEND = "Отправить";

    /** Как часто осматриваем экран. */
    private static final long SCAN_INTERVAL_MS = 400L;
    /** Минимальный промежуток между любыми двумя нажатиями. */
    private static final long MIN_CLICK_GAP_MS = 700L;
    /** Не реагируем на шквал событий чаще, чем раз в столько мс. */
    private static final long EVENT_THROTTLE_MS = 150L;
    /** Сколько уровней вверх ищем кликабельного родителя. */
    private static final int PARENT_LOOKUP_DEPTH = 8;

    private static volatile ClickerService instance;

    private final Handler handler = new Handler(Looper.getMainLooper());

    private long lastAnyClickAt = 0L;
    private long lastScanAt = 0L;
    /** true, пока нажатый «Отправить» ещё не исчез с экрана. */
    private boolean waitingSendGone = false;
    private boolean receiverRegistered = false;

    private final Runnable scanTask = new Runnable() {
        @Override
        public void run() {
            if (!ClickerState.isRunning()) {
                return;
            }
            safeScan();
            handler.postDelayed(this, SCAN_INTERVAL_MS);
        }
    };

    private final BroadcastReceiver screenReceiver = new BroadcastReceiver() {
        @Override
        public void onReceive(Context context, Intent intent) {
            if (Intent.ACTION_SCREEN_OFF.equals(intent.getAction())) {
                stopClicking("Остановлено: экран заблокирован");
            }
        }
    };

    // ---------------------------------------------------------------- API для Activity

    public static boolean isConnected() {
        return instance != null;
    }

    public static boolean start() {
        ClickerService service = instance;
        if (service == null) {
            return false;
        }
        service.startClicking();
        return true;
    }

    public static void stop() {
        ClickerService service = instance;
        if (service != null) {
            service.stopClicking("Остановлено");
        } else {
            ClickerState.setRunning(false);
            ClickerState.setStatus("Остановлено");
        }
    }

    // ---------------------------------------------------------------- жизненный цикл

    @Override
    protected void onServiceConnected() {
        super.onServiceConnected();
        instance = this;
        if (!receiverRegistered) {
            IntentFilter filter = new IntentFilter();
            filter.addAction(Intent.ACTION_SCREEN_OFF);
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                registerReceiver(screenReceiver, filter, Context.RECEIVER_NOT_EXPORTED);
            } else {
                registerReceiver(screenReceiver, filter);
            }
            receiverRegistered = true;
        }
        ClickerState.setRunning(false);
        ClickerState.setStatus("Остановлено");
    }

    @Override
    public boolean onUnbind(Intent intent) {
        shutdown();
        return super.onUnbind(intent);
    }

    @Override
    public void onDestroy() {
        shutdown();
        super.onDestroy();
    }

    private void shutdown() {
        handler.removeCallbacks(scanTask);
        ClickerState.setRunning(false);
        ClickerState.setStatus("Остановлено");
        if (receiverRegistered) {
            try {
                unregisterReceiver(screenReceiver);
            } catch (Throwable ignored) {
                // уже снят
            }
            receiverRegistered = false;
        }
        if (instance == this) {
            instance = null;
        }
    }

    @Override
    public void onInterrupt() {
        // ничего
    }

    @Override
    public void onAccessibilityEvent(AccessibilityEvent event) {
        if (!ClickerState.isRunning()) {
            return;
        }
        long now = SystemClock.elapsedRealtime();
        if (now - lastScanAt < EVENT_THROTTLE_MS) {
            return;
        }
        safeScan();
    }

    // ---------------------------------------------------------------- запуск/останов

    private void startClicking() {
        // новый сеанс — первое «Повторить» нажимаем сразу
        ClickerState.setLastRepeatClickAt(0L);
        lastAnyClickAt = 0L;
        waitingSendGone = false;
        ClickerState.setRunning(true);
        ClickerState.setStatus("Работает");
        handler.removeCallbacks(scanTask);
        handler.post(scanTask);
    }

    private void stopClicking(String status) {
        handler.removeCallbacks(scanTask);
        ClickerState.setRunning(false);
        ClickerState.setStatus(status);
    }

    // ---------------------------------------------------------------- осмотр экрана

    private void safeScan() {
        lastScanAt = SystemClock.elapsedRealtime();
        try {
            scanOnce();
        } catch (Throwable ignored) {
            // окно могло исчезнуть прямо во время обхода — просто ждём следующий проход
        }
    }

    private void scanOnce() {
        AccessibilityNodeInfo root = getRootInActiveWindow();
        if (root == null) {
            return;
        }
        try {
            long now = SystemClock.elapsedRealtime();

            List<AccessibilityNodeInfo> send = findTargets(root, TEXT_SEND);
            if (send.isEmpty()) {
                // кнопка пропала — значит прошлое нажатие сработало
                waitingSendGone = false;
            } else {
                if (!waitingSendGone && now - lastAnyClickAt >= MIN_CLICK_GAP_MS && click(send)) {
                    waitingSendGone = true;
                    lastAnyClickAt = now;
                    ClickerState.setStatus("Нажато «Отправить»");
                }
                // пока «Отправить» на экране, «Повторить» не трогаем
                return;
            }

            List<AccessibilityNodeInfo> repeat = findTargets(root, TEXT_REPEAT);
            if (repeat.isEmpty()) {
                return;
            }
            long last = ClickerState.getLastRepeatClickAt();
            long waited = now - last;
            if (last != 0L && waited < ClickerState.REPEAT_COOLDOWN_MS) {
                long left = (ClickerState.REPEAT_COOLDOWN_MS - waited + 999L) / 1000L;
                ClickerState.setStatus("Пауза перед «Повторить»: " + left + " с");
                return;
            }
            if (now - lastAnyClickAt >= MIN_CLICK_GAP_MS && click(repeat)) {
                ClickerState.setLastRepeatClickAt(now);
                lastAnyClickAt = now;
                ClickerState.setStatus("Нажато «Повторить»");
            }
        } finally {
            recycle(root);
        }
    }

    /** Видимые и доступные узлы, чей текст или описание содержит нужную надпись. */
    private List<AccessibilityNodeInfo> findTargets(AccessibilityNodeInfo root, String text) {
        List<AccessibilityNodeInfo> result = new ArrayList<>();
        List<AccessibilityNodeInfo> found = root.findAccessibilityNodeInfosByText(text);
        if (found == null) {
            return result;
        }
        for (AccessibilityNodeInfo node : found) {
            if (node == null) {
                continue;
            }
            if (node.isVisibleToUser() && node.isEnabled()) {
                result.add(node);
            } else {
                recycle(node);
            }
        }
        return result;
    }

    /** Нажимает первый узел, который удалось нажать. */
    private boolean click(List<AccessibilityNodeInfo> nodes) {
        boolean clicked = false;
        for (AccessibilityNodeInfo node : nodes) {
            if (!clicked && clickNode(node)) {
                clicked = true;
            }
        }
        for (AccessibilityNodeInfo node : nodes) {
            recycle(node);
        }
        return clicked;
    }

    private boolean clickNode(AccessibilityNodeInfo node) {
        // 1. сам узел
        if (node.isClickable() && node.performAction(AccessibilityNodeInfo.ACTION_CLICK)) {
            return true;
        }
        // 2. ближайший кликабельный родитель (текст часто лежит внутри кнопки)
        AccessibilityNodeInfo parent = node.getParent();
        for (int i = 0; i < PARENT_LOOKUP_DEPTH && parent != null; i++) {
            if (parent.isClickable() && parent.isEnabled()
                    && parent.performAction(AccessibilityNodeInfo.ACTION_CLICK)) {
                recycle(parent);
                return true;
            }
            AccessibilityNodeInfo next = parent.getParent();
            recycle(parent);
            parent = next;
        }
        recycle(parent);
        // 3. жест по центру кнопки
        return tapAt(node);
    }

    private boolean tapAt(AccessibilityNodeInfo node) {
        Rect bounds = new Rect();
        node.getBoundsInScreen(bounds);
        if (bounds.width() <= 0 || bounds.height() <= 0) {
            return false;
        }
        Path path = new Path();
        path.moveTo(bounds.exactCenterX(), bounds.exactCenterY());
        GestureDescription gesture = new GestureDescription.Builder()
                .addStroke(new GestureDescription.StrokeDescription(path, 0L, 50L))
                .build();
        return dispatchGesture(gesture, null, null);
    }

    @SuppressWarnings("deprecation")
    private void recycle(AccessibilityNodeInfo node) {
        if (node == null) {
            return;
        }
        try {
            node.recycle();
        } catch (Throwable ignored) {
            // на новых версиях Android recycle() уже не нужен
        }
    }
}
