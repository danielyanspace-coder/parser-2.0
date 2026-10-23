package ru.autoclick.repeater;

/** Общее состояние между Activity и сервисом (один процесс). */
public final class ClickerState {

    /** Пауза между нажатиями на «Повторить». */
    public static final long REPEAT_COOLDOWN_MS = 20_000L;

    private static volatile boolean running = false;
    private static volatile String status = "Остановлено";
    /** SystemClock.elapsedRealtime() последнего нажатия на «Повторить», 0 — ещё не нажимали. */
    private static volatile long lastRepeatClickAt = 0L;

    private ClickerState() {
    }

    public static boolean isRunning() {
        return running;
    }

    public static void setRunning(boolean value) {
        running = value;
    }

    public static String getStatus() {
        return status;
    }

    public static void setStatus(String value) {
        status = value;
    }

    public static long getLastRepeatClickAt() {
        return lastRepeatClickAt;
    }

    public static void setLastRepeatClickAt(long value) {
        lastRepeatClickAt = value;
    }
}
