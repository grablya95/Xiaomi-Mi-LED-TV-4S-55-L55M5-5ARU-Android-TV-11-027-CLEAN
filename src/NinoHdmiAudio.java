package com.mediatek.tvinputservice;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.media.AudioDeviceCallback;
import android.media.AudioDeviceInfo;
import android.media.AudioManager;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;
import android.view.Surface;
import java.lang.reflect.Method;

/** Only the physical Nino HDMI inputs use the chip's separate speaker path. */
public final class NinoHdmiAudio extends BroadcastReceiver {
    private static final String TAG = "NinoHdmiAudio";
    private static final int MUSIC = AudioManager.STREAM_MUSIC;
    private static final int SPEAKER = 2;
    private static final Handler main = new Handler(Looper.getMainLooper());
    private static NinoHdmiAudio active;
    private static Method set, devices, override;
    private final Context context;
    private final Object hardware;
    private final Object session;
    private final AudioManager audio;
    private boolean direct;
    private boolean registered;
    private boolean watching;
    private float streamLevel;
    private int last = -1;
    private final Runnable refresh = () -> sync(true);
    private final Runnable settle = () -> sync(false);
    private final AudioDeviceCallback routes = new AudioDeviceCallback() {
        @Override public void onAudioDevicesAdded(AudioDeviceInfo[] info) { routeChanged(); }
        @Override public void onAudioDevicesRemoved(AudioDeviceInfo[] info) { routeChanged(); }
    };
    private NinoHdmiAudio(Context c, Object owner, Object hw, float volume) {
        session = owner;
        hardware = hw;
        context = c.getApplicationContext();
        audio = (AudioManager)context.getSystemService(Context.AUDIO_SERVICE);
        streamLevel = volume >= 0 && volume <= 1 ? volume : 1;
    }
    private static void load() throws Exception {
        if (override != null) return;
        Class<?> sys = Class.forName("android.media.AudioSystem");
        set = sys.getMethod("setParameters",String.class);
        devices = sys.getMethod("getDevicesForStream",int.class);
        override = Class.forName("android.media.tv.TvInputManager$Hardware")
                .getMethod("overrideAudioSink",int.class,String.class,int.class,int.class,int.class);
    }
    // Invoked immediately before Hardware.setSurface. Other inputs retain original routing.
    public static void attach(Object owner, Context service, Object hw, Surface surface, float volume) {
        if (!service.getClass().getName().equals("com.mediatek.tvinput.hdmi.HDMIInputService")) return;
        if (surface == null) { release(owner); return; }
        if (hw == null) return;
        try {
            load();
            synchronized (NinoHdmiAudio.class) {
                if (active != null && (active.hardware != hw || active.session != owner)) {
                    active.close();
                }
                if (active == null) {
                    active = new NinoHdmiAudio(service, owner, hw, volume);
                    active.start();
                }
                active.sync(true);
                active.recheck();
            }
        } catch (Exception e) {
            release(owner);
            Log.e(TAG,"Cannot attach speaker controller",e);
        }
    }
    private void start() {
        IntentFilter filter = new IntentFilter("android.media.VOLUME_CHANGED_ACTION");
        filter.addAction("android.media.STREAM_MUTE_CHANGED_ACTION");
        filter.addAction("android.media.MASTER_MUTE_CHANGED_ACTION");
        filter.addAction("android.media.STREAM_DEVICES_CHANGED_ACTION");
        filter.addAction(Intent.ACTION_SCREEN_ON);
        context.registerReceiver(this,filter,null,main);
        registered = true;
        audio.registerAudioDeviceCallback(routes,main);
        watching = true;
    }
    private void recheck() {
        main.removeCallbacks(refresh);
        // On a fresh tune the vendor audio engine reinitialises after the surface.
        for (int delay : new int[]{180,650,1300,2600}) main.postDelayed(refresh,delay);
    }
    private void routeChanged() {
        synchronized (NinoHdmiAudio.class) {
            if (active != this) return;
            main.removeCallbacks(settle);
            main.postDelayed(settle,140);
        }
    }
    @Override public void onReceive(Context c, Intent event) {
        if (event.getIntExtra("android.media.EXTRA_VOLUME_STREAM_TYPE",MUSIC) != MUSIC) return;
        sync(Intent.ACTION_SCREEN_ON.equals(event.getAction()));
        routeChanged();
    }
    public static synchronized void volume(Object owner, float level) {
        if (active == null || active.session != owner || !(level >= 0 && level <= 1)) return;
        active.streamLevel = level;
        active.sync(false);
    }
    public static synchronized void release(Object owner) {
        if (active != null && active.session == owner) active.close();
    }
    private void close() {
        active = null;
        main.removeCallbacks(refresh);
        main.removeCallbacks(settle);
        try { if (registered) context.unregisterReceiver(this); }
        catch (RuntimeException e) { Log.w(TAG,"Receiver cleanup",e); }
        try { if (watching) audio.unregisterAudioDeviceCallback(routes); }
        catch (RuntimeException e) { Log.w(TAG,"Callback cleanup",e); }
        Log.i(TAG,"HDMI session ended");
    }
    private void sync(boolean force) {
        synchronized (NinoHdmiAudio.class) {
            if (this != active) return;
            try {
                int mask = (Integer) devices.invoke(null, MUSIC);
                boolean useChip = mask == SPEAKER;
                if (useChip != direct) {
                    // On this build an unmatched address removes the TIF software
                    // copy only. Xiaomi connects its physical HDMI path separately.
                    override.invoke(hardware, useChip ? SPEAKER : 0,
                            useChip ? "nino-hdmi-direct" : "", 0, 1, 1);
                    direct = useChip;
                    last = -1;
                    Log.i(TAG,"speakerDirect=" + direct + " mask=" + mask);
                }
                if (!direct) return;
                int max = audio.getStreamMaxVolume(MUSIC);
                if (max <= 0) return;
                int index = audio.isStreamMute(MUSIC) ? 0 : audio.getStreamVolume(MUSIC);
                int target = Math.min(100, Math.max(0, Math.round(100f * streamLevel * index / max)));
                if (!force && last == target) return;
                int status = (Integer)set.invoke(null, "spk_volume=" + target);
                if (status == 0) {
                    if (last != target) Log.i(TAG,"speaker=" + target + " music=" + index);
                    last = target;
                } else Log.w(TAG,"Speaker control failed " + status);
            } catch (Exception e) { Log.e(TAG,"Speaker sync failed",e); }
        }
    }
}
