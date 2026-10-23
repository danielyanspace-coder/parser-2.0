package ru.autoclick.repeater;

import android.app.Activity;
import android.content.Intent;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.view.View;
import android.widget.Button;
import android.widget.TextView;
import android.widget.Toast;

public class MainActivity extends Activity {

    private static final long UI_REFRESH_MS = 300L;

    private Button btnToggle;
    private Button btnSettings;
    private TextView tvStatus;
    private TextView tvHint;

    private final Handler handler = new Handler(Looper.getMainLooper());

    private final Runnable uiTask = new Runnable() {
        @Override
        public void run() {
            refresh();
            handler.postDelayed(this, UI_REFRESH_MS);
        }
    };

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);

        btnToggle = findViewById(R.id.btnToggle);
        btnSettings = findViewById(R.id.btnSettings);
        tvStatus = findViewById(R.id.tvStatus);
        tvHint = findViewById(R.id.tvHint);

        btnToggle.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                onToggle();
            }
        });

        btnSettings.setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                openAccessibilitySettings();
            }
        });
    }

    @Override
    protected void onResume() {
        super.onResume();
        handler.removeCallbacks(uiTask);
        handler.post(uiTask);
    }

    @Override
    protected void onPause() {
        handler.removeCallbacks(uiTask);
        super.onPause();
    }

    private void onToggle() {
        if (!ClickerService.isConnected()) {
            Toast.makeText(this,
                    "Сначала включите службу «Автокликер» в «Специальных возможностях»",
                    Toast.LENGTH_LONG).show();
            openAccessibilitySettings();
            return;
        }
        if (ClickerState.isRunning()) {
            ClickerService.stop();
        } else {
            ClickerService.start();
        }
        refresh();
    }

    private void openAccessibilitySettings() {
        try {
            Intent intent = new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS);
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            startActivity(intent);
        } catch (Throwable t) {
            Toast.makeText(this, "Не удалось открыть настройки", Toast.LENGTH_LONG).show();
        }
    }

    private void refresh() {
        boolean connected = ClickerService.isConnected();
        boolean running = ClickerState.isRunning();

        btnToggle.setText(running ? "Остановить" : "Включить");
        tvStatus.setText("Состояние: " + (connected ? ClickerState.getStatus()
                : "служба выключена в «Специальных возможностях»"));
        tvHint.setText(connected ? "" : "Настройки → Специальные возможности → Автокликер → включить");
        btnSettings.setVisibility(connected ? View.GONE : View.VISIBLE);
    }
}
