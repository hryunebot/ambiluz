from pathlib import Path
import numpy as np
import pytest
from ambiluz.config import Config
from ambiluz.engine import Engine
from ambiluz.device import SerialDevice
@pytest.fixture
def screen(monkeypatch):
    monkeypatch.setattr(Engine,"_subscribe_power_events",lambda self:None)
    monkeypatch.setattr(Engine,"_ensure_device",lambda self,t:None)
    cfg=Config(str(Path(__file__).resolve().parent/"synthetic-ska134.json"))
    e=Engine(cfg)
    e.detected_model="SKA134"; e.capture.state="running"
    d=SerialDevice("sim");d.model="SKA134";d.wait_until_ready=lambda:None;d._write_all=lambda data:setattr(d,"out",data)
    e.dev=d
    def tick(frame,full=False):
        e.capture.frame=frame;e.capture.frame_count+=1;e.capture.fullscreen=full
        e._frame(e.capture.frame_count/30,1/30)
        assert d.out[:6]==b"Ada\x00\x00\x5d" and len(d.out)==285
        return np.frombuffer(d.out[6:],np.uint8).reshape(-1,3).astype(int)
    frame=np.full((66,160,3),80,np.uint8)
    for _ in range(35):tick(frame)
    return e,tick,frame

@pytest.mark.parametrize("level",[0,255])
def test_page_reload(screen,level):
    e,tick,frame=screen
    prev=tick(frame)
    flash=np.full_like(frame,level)
    assert np.array_equal(tick(flash),prev)
    assert np.array_equal(tick(frame),prev)
    for _ in range(5):end=tick(flash)
    if level==0:
        assert end.max()==0 and e.diag["blackout"]==1
    else:
        assert end.max()>200 and e.diag["blackout"]==0

@pytest.mark.parametrize("x,y,w,h",[(145,51,15,15),(122,48,27,18),(1,12,17,7)])
def test_ui_highlight_and_scroll(screen,x,y,w,h):
    e,tick,img=screen
    base=tick(img)
    f=img.copy();f[y:y+h,x:x+w]=230
    assert np.array_equal(tick(f),base)
    assert np.array_equal(tick(img),base)
    tick(f)
    out=tick(f)
    # The second sample of a banner should stay dim while tiny details
    # remain responsive. A persistent banner must then become visible.
    if h >= 15:
        assert out.max() <= base.max()+12
        for _ in range(4):
            out = tick(f)
    assert out.max()>base.max()+20
    assert np.sum((out!=base).any(axis=1))<=18

def test_alert_with_bars_and_window_switch(screen):
    e,tick,img=screen
    movie=img.copy();movie[:,:20]=0;movie[:,140:]=0
    for i in range(60):base=tick(movie,True)
    assert e.active_sync_region=="movie"
    alert=movie.copy();alert[49:64,142:159]=245
    for _ in range(35):
        assert np.array_equal(base,tick(alert,True))
        assert e.active_sync_region=="movie"
    app=img.copy();app[:]=(0,200,0)
    tick(app);out=tick(app)
    assert e.active_sync_region=="full" and np.min(out[:,1])>=165
    for _ in range(14):tick(app,True)
    assert e.active_sync_region=="full"

def test_real_power_off(screen):
    e,tick,img=screen
    e.cfg.set("power",False)
    for _ in range(17):result=tick(img)
    assert not result.any()


@pytest.mark.parametrize("pattern",["black","white","right","page"])
def test_repeated_grab_not_a_new_sample(screen,pattern):
    e,tick,img=screen
    prev=tick(img)
    f=img.copy()
    if pattern=="black": f.fill(0)
    if pattern=="white": f.fill(255)
    if pattern=="right": f[:11,140:]=210
    if pattern=="page":
        f.fill(235)
        f[:,:25]=43
    assert np.array_equal(tick(f),prev)
    n=e.capture.frame_count
    for i in (1,2):
        assert e._frame((n+i)/30,1/30)==93
        assert np.array_equal(np.frombuffer(e.dev.out[6:],np.uint8).reshape(-1,3),prev)
    assert e.diag["reused_pending"]==2
    assert np.array_equal(tick(img),prev)
    assert e.diag["blackout"]==0
    assert np.array_equal(tick(f),prev)
    if pattern in ("white", "page"):
        # The desktop white guard now covers the next two fresh captures.
        for _ in range(2):
            assert np.array_equal(tick(f)[0:21],prev[0:21])
    if pattern in ("right","black"):
        assert abs(tick(f)-prev).max() <= 12
    if pattern == "right":
        for _ in range(2):
            tick(f)
    assert abs(tick(f)-prev).max()>30

def test_static_black_grab_expires(screen):
    e,tick,img=screen
    tick(img*0)
    for i in range(6):
        e._frame((e.capture.frame_count+i+1)/30,1/30)
    assert not any(e.dev.out[6:])
    assert e.diag["blackout"]==1

def test_transmitted_excursion_and_sustained_cut(screen):
    e,tick,img=screen
    e._wire_history.clear()
    base=np.full((93,3),44,np.uint8)
    bright=base.copy()
    bright[19:23]=168
    for idx,a in enumerate([base,bright,bright,base,base]):
        e._watch_wire(a.tobytes(),idx/30)
    assert e.diag["pulse"]==1 and e.diag["upper_right_pulse"]==1
    assert e.diag["last_pulse_leds"]==4
    assert e.diag["last_pulse_delta"]==124
    # Hold the original scene longer than three frames before a distinct cut.
    for idx in range(5,12):e._watch_wire(base.tobytes(),idx/30)
    for idx in range(12,20):e._watch_wire(bright.tobytes(),idx/30)
    assert e.diag["pulse"]==1

@pytest.mark.parametrize("length",[2,3])
@pytest.mark.parametrize("value",[27,133])
def test_brief_return_in_upper_corner(screen,length,value):
    e,tick,img=screen
    prev=tick(img)
    f=img.copy(); f[:16,135:]=value
    seq=[tick(f) for i in range(length)] + [tick(img) for i in range(7)]
    assert abs(np.stack(seq)-prev).max()<=18
    assert np.array_equal(seq[-1],prev)
    assert e.diag["before_pulse"]>=1 and e.diag["before_upper_right"]>=1
    assert e.diag["last_before_leds"]==13
    assert e.diag["last_before_delta"]>=35
    assert e.diag["last_before_output_delta"]<=18
    assert e.diag["pulse"]==0

def test_real_hold_and_scene_cut(screen):
    e,tick,img=screen
    prev=tick(img)
    f=img.copy();f[:16,135:]=133
    seq=[tick(f) for i in range(8)]
    rise=[int(abs(x-prev).max()) for x in seq]
    assert sorted(rise)==rise and 45<=rise[5]<=47
    assert np.array_equal(seq[5],seq[-1])
    tick(img);tick(img)
    broad=tick(img+53)
    assert abs(broad-prev).max()>=40 and (broad[:,0]-prev[:,0]).min()>=40

def test_reused_grab_during_ramp(screen):
    e,tick,img=screen
    f=img.copy();f[:16,135:]=133
    tick(f);out=tick(f)
    for i in range(1,4):
        e._frame((e.capture.frame_count+i)/30,1/30)
        assert np.array_equal(out,np.frombuffer(e.dev.out[6:],np.uint8).reshape(-1,3))
    e._frame((e.capture.frame_count+5)/30,1/30)
    assert np.frombuffer(e.dev.out[6:],np.uint8).max()>out.max()+30

def test_cancel_pending_for_power_off(screen):
    e,tick,img=screen
    f=img.copy();f[:16,135:]=133
    tick(f);tick(f)
    e.cfg.set("power",False)
    for i in range(17):out=tick(f)
    assert not out.any() and e._ramp is None

@pytest.mark.parametrize("focus",[False,True])
@pytest.mark.parametrize("ticks",[1,2,3])
def test_left_window_with_right_flash(screen,focus,ticks):
    e,tick,img=screen
    prev=tick(img)
    mid=img.copy(); mid[:,:80]=119; mid[:16,138:]=134
    end=img.copy(); end[:,:80]=160
    if focus:
        e.capture.focus_serial+=1
    out=np.stack([tick(mid) for i in range(ticks)]+[tick(end) for i in range(12)])
    assert abs(out[:,16:28]-prev[16:28]).max() <= (2 if focus else 17)
    assert e.diag["switches"]==int(focus)
    assert e.diag["upper_right_pulse"]==0
    assert abs(out[-1]-out[-3]).max()==0 and out[-1,72,0]-prev[72,0]>65
    if ticks>=2:
        assert e.diag["before_upper_right"]>=1
        event=e.diag["events"][-1]
        assert event["raw_corner"]==54 and event["raw_left"]==80
        assert event["corner"] and event["stage"]=="before"
        if focus: assert 0 <= event["since_switch_ms"] <= 220

@pytest.mark.parametrize("left",[True,False])
def test_unchanged_opposite_half(screen,left):
    e,tick,img=screen
    prev=tick(img)
    rng=np.random.default_rng(724)
    for i in range(45):
        f=img.copy()
        zone=f[:,:80] if left else f[:,80:]
        zone[:]=rng.integers(0,256,3)
        if i%14==0:e.capture.focus_serial+=1
        out=tick(f)
        unchanged=slice(None,46) if left else slice(47,None)
        assert np.array_equal(out[unchanged],prev[unchanged])

def test_crossfade_keeps_sending_and_honors_power(screen):
    e,tick,img=screen
    before=tick(img)
    e.capture.focus_serial+=1
    assert np.array_equal(tick(img+53),before)
    assert e.diag["focus_ticks"]==1
    e.cfg.set("power",False)
    for i in range(18):last=tick(img+53)
    assert last.max()==0 and e._focus_state is None

def test_right_ramp_independent_of_left(screen):
    e,tick,img=screen
    def receive(move):
        for i in range(15):tick(img)
        seq=[]
        for i in range(9):
            f=img.copy()
            if move:f[:,:80]=(119 if i<3 else 160)
            if i<3:f[:16,138:]=134
            seq.append(tick(f)[16:28])
        return np.stack(seq)
    assert np.array_equal(receive(True),receive(False))

from ambiluz.aspect import AutoBorders, aspect_label

def _letterbox(x, y=0, color=(80,80,80)):
    f=np.zeros((66,160,3),np.uint8)
    f[y:66-y,x:160-x]=color
    return f

def test_auto_resize_transition_without_black_sides(screen):
    e,tick,img=screen
    e.capture.screen_size=(3440,1440)
    expected=tick(img,True)
    for x,label in [(47,"1:1"),(36,"4:3"),(20,"16:9"),(0,"3440×1440"),(35,"4:3"),(0,"3440×1440")]:
        f=_letterbox(x)
        for i in range(12):
            assert np.array_equal(tick(f,True),expected)
            assert e.auto_view["pending"]==(i+1 if i<2 else 0)
            if i>=2:
                assert e.auto_view["aspect"]==label
                assert e.auto_view["bounds"]==(0,66,x,160-x)
                assert e.active_sync_region==("movie" if x else "full")
    assert e.diag["aspect_changes"]==6
    assert e.diag["blackout"]==0 and e.diag["bar_holds"]==4

@pytest.mark.parametrize("overlay", ["tiny","subtitle","bottom","side","logos","dark"])
def test_auto_does_not_reframe_on_overlays(screen,overlay):
    e,tick,img=screen
    f=_letterbox(36)
    for i in range(12):tick(f,True)
    initial=e.border_crop
    if overlay=="tiny":
        f[:]=0;f[28:30,70:88]=255
    if overlay=="subtitle":f[50:54,9:151]=245
    if overlay=="bottom":f[-3:,:]=255
    if overlay=="side":f[40:62,130:]=255
    if overlay=="logos":f[6:17,:16]=200;f[6:17,144:]=200
    if overlay=="dark":f[:]=0
    for i in range(20):
        out=tick(f,True)
        assert e.border_crop==initial
    if overlay=="dark":assert out.max()==0
    assert e.diag["aspect_changes"]==1

def test_auto_skips_duplicate_grabs_and_glitches(screen):
    e,tick,img=screen
    narrow=_letterbox(36)
    tick(img,True)
    tick(narrow,True)
    n=e.capture.frame_count
    for i in range(1,8):
        e._frame((n+i)/30,1/30)
        assert e.auto_view["pending"]==1 and e.active_sync_region=="full"
    assert e.diag["bar_holds"]<=3
    tick(img,True)
    assert e.auto_view["pending"]==0
    for i in range(9):
        tick(narrow,True);tick(narrow,True);tick(img,True)
    assert e.diag["aspect_changes"]==0
    for i in range(10):tick(narrow,True)
    assert e.active_sync_region=="movie"
    tick(narrow,False)
    assert e.active_sync_region=="full" and e.auto_view["fullscreen"] is False

def test_auto_resamples_new_edges_on_expansion(screen):
    e,tick,img=screen
    f=_letterbox(36,0,(130,60,60))
    for i in range(30):tick(f,True)
    full=f.copy()
    full[:,:36]=(0,180,0);full[:,124:]=(0,0,180)
    seq=[tick(full,True) for i in range(12)]
    assert e.active_sync_region=="full"
    assert seq[-1][82,1]>140 and seq[-1][8,2]>95
    assert seq[-1][82,0]<5 and seq[-1][8,0]<5
    for i in range(12):out=tick(f,True)
    assert out[82,0]>80 and out[8,0]>80
    assert e.active_sync_region=="movie" and e.diag["aspect_changes"]==3

def test_auto_mixed_borders_wobble():
    b=AutoBorders()
    for i in range(20):
        b.update(_letterbox(20+i%2,6),i+1,1/30,True)
    assert b.current==(6,60,20,140)
    for i in range(20):
        f=_letterbox(20,6);f[-2:]=255
        b.update(f,i+21,1/30,True)
        assert b.current==(6,60,20,140)
    assert aspect_label((0,66,47,113),(66,160),(3440,1440))=="1:1"

@pytest.mark.parametrize("wide",[False,True])
@pytest.mark.parametrize("length",[1,2,4,5,6])
@pytest.mark.parametrize("level",[0,14])
def test_desktop_near_black_repaint(screen,wide,length,level):
    e,tick,img=screen
    img.fill(61)
    for _ in range(20):base=tick(img)
    low=img.copy()
    low[:,:(80 if wide else 20)]=level
    seq=[tick(low) for _ in range(length)]+[tick(img) for _ in range(10)]
    assert np.array_equal(np.stack(seq)[:,72:],np.broadcast_to(base[72:],(len(seq),21,3)))
    assert all(np.array_equal(frame[:21],base[:21]) for frame in seq)
    assert e.diag['left_events']==0 and e.diag['dip_holds']>=1
    assert e.diag['last_dip_guard']['left']==21

def test_telegram_tab_with_new_content(screen):
    e,tick,img=screen
    img.fill(61)
    for _ in range(15):base=tick(img)
    low=img.copy()
    low[:57,:80]=0
    low[:,132:]=(150,95,90)
    result=[tick(low) for _ in range(5)]
    # Physical LED 72 is top left. The first 18 zones end at y=56.57.
    # Zone 90 straddles y=57: only 3/22 of it is covered by the repaint.
    assert e.diag["last_dip_guard"]["left"]==18
    assert all(np.array_equal(o[72:90],base[72:90]) for o in result)
    assert all(np.array_equal(o[91:],base[91:]) for o in result)
    assert 45<=result[-1][90,0]<=47
    assert result[-1][8,0]>base[8,0]+30
    new=img.copy()
    new[:,:80]=(32,117,38)
    for _ in range(10):f=tick(new)
    assert f[80,1]>90
    assert e.diag['dip_returns']>=1

@pytest.mark.parametrize("width",[20,80])
def test_desktop_side_really_turns_black(screen,width):
    e,tick,img=screen
    low=img.copy()
    low[:,:width]=0
    seq=[tick(low)[77,0] for _ in range(15)]
    assert seq[9]==0 and seq[-1]==0 and seq==sorted(seq,reverse=True)
    assert e.diag['dip_fades']>=1

def test_video_has_no_desktop_hold(screen):
    e,tick,img=screen
    for _ in range(10):tick(img,True)
    low=img.copy()
    low[:,:80]=0
    assert tick(low,True)[80,0]<=3
    assert not e.diag['dip_holds']

def test_off_and_black_during_hold(screen):
    e,tick,img=screen
    low=img.copy();low[:,:80]=0
    tick(low)
    for _ in range(6):out=tick(img*0)
    assert not out.any()
    for _ in range(12):tick(img)
    tick(low)
    e.cfg.set("power",False)
    for _ in range(17):out=tick(img)
    assert not out.any() and e._dip_guard.key is None

def test_guard_expires_on_missing_refresh(screen):
    e,tick,img=screen
    low=img.copy();low[:,:80]=0
    tick(low)
    for i in range(1,19):
        e._frame((e.capture.frame_count+i)/30,1/30)
    assert not any(e.dev.out[6+72*3:])

@pytest.mark.parametrize("width", [60, 80, 160])
@pytest.mark.parametrize("duration", [1, 2, 3])
@pytest.mark.parametrize("left", [True, False])
def test_short_white_repaint(screen, width, duration, left):
    e, tick, img = screen
    ref = tick(img)
    flash = img.copy()
    flash[:, :width] = 255
    if not left:
        flash = flash[:, ::-1].copy()
    side = slice(72, 93) if left else slice(0, 21)
    out = [tick(flash) for _ in range(duration)] + [tick(img) for _ in range(6)]
    assert all(np.array_equal(frame[side], ref[side]) for frame in out)
    assert e.diag["white_holds"] == 1
    assert e.diag["white_returns"] == 1 and not e.diag["dip_holds"]

@pytest.mark.parametrize("width", [60, 80, 160])
def test_real_white_is_not_frozen(screen, width):
    e, tick, img = screen
    base = tick(img)
    flash = img.copy()
    flash[:, :width] = 255
    out = [tick(flash)[83, 0] for _ in range(10)]
    assert out[:3] == [base[83, 0]] * 3
    assert out[3] > 190 and out[4] > 200
    assert out == sorted(out) and e.diag["white_releases"] == 1

@pytest.mark.parametrize("fps", [20, 24, 30, 45, 60])
def test_white_uses_elapsed_time_not_captures(fps):
    from ambiluz.desktop_dip import DesktopDipGuard
    side = np.repeat([0, 1, 2], [21, 51, 21])
    guard = DesktopDipGuard({})
    samples = np.full((93, 3), 57, np.float32)
    guard.apply(samples, 0., "monitor", side)
    white = samples.copy()
    white[:21] = 245
    for i in range(fps // 4):
        guard.apply(white, 1. + i / fps, "monitor", side)
        if i / fps < .09:
            assert guard.white_hold[:21].all() and not guard.white_hold[21:].any()
        else:
            assert guard.white_hold is None
    assert guard.diag["white_holds"] == guard.diag["white_releases"] == 1

def test_white_does_not_hold_colored_neighbor(screen):
    e, tick, img = screen
    base = tick(img)
    both = img.copy()
    both[:, :80] = 255
    both[:, 80:] = (40, 190, 75)
    out = [tick(both) for _ in range(3)]
    assert all(np.array_equal(frame[72:], base[72:]) for frame in out)
    assert out[0][8, 1] > base[8, 1] + 40

def test_white_repaint_on_dark_desktop_does_not_leave_false_dip(screen):
    e, tick, img = screen
    img.fill(12)
    for _ in range(20):
        base = tick(img)
    flash = img.copy()
    flash[:, :80] = 255
    for frame in [flash] * 3 + [img] * 10:
        assert np.array_equal(tick(frame), base)
    assert not e.diag["dip_holds"]

def test_white_repaint_off_and_video_bypass(screen):
    e, tick, img = screen
    flash = img.copy()
    flash[:, :80] = 255
    tick(flash)
    assert e._dip_guard.white_hold is not None
    tick(flash, True)
    assert e._dip_guard.white_hold is None
    for _ in range(12):
        tick(img)
    tick(flash)
    e.cfg.set("power", False)
    for _ in range(18):
        out = tick(flash)
    assert e._dip_guard.white_hold is None and not out.any()

def test_white_repaint_goes_to_full_black(screen):
    e, tick, img = screen
    tick(img * 0 + 255)
    for _ in range(6):
        out = tick(img * 0)
    assert not out.any() and e._dip_guard.white_hold is None

def test_white_repaint_expires_on_static_frame(screen):
    e, tick, img = screen
    tick(img * 0 + 255)
    for i in range(1, 10):
        e._frame((e.capture.frame_count+i)/30, 1/30)
    assert e.dev.out[6 + 83*3] > 200 and e.diag["white_releases"] == 1

def test_no_white_hold_for_ramp_or_saturated_colors(screen):
    e, tick, img = screen
    for v in range(80, 256, 5):
        tick(img * 0 + v)
    tick(img)
    red = img.copy()
    red[:] = (255, 20, 20)
    for _ in range(4):
        out = tick(red)
    assert out[83, 0] > 200 and not e.diag["white_holds"]

@pytest.mark.parametrize("fps", [20, 24, 30, 45, 60])
def test_static_white_grab_does_not_restart_the_timer(screen, fps):
    e, tick, img = screen
    base = tick(img)[83, 0]
    start = e.capture.frame_count/30 + 1/fps
    e.capture.frame_count += 1
    e.capture.frame = img * 0 + 255
    for i in range(15):
        e._frame(start + i/fps, 1/fps)
        if i/fps < .09:
            assert e.dev.out[6+83*3] == base
        else:
            assert e.dev.out[6+83*3] > base+60
    assert e.diag["white_releases"] == 1

@pytest.mark.parametrize("steps", [(32,0,0,0,0), (30,0,0,0), (0,0,0,31,0,0)])
@pytest.mark.parametrize("left", [True, False])
def test_two_step_desktop_dip(screen, steps, left):
    e, tick, img = screen
    img.fill(61)
    for _ in range(20):
        ref = tick(img)
    side = slice(72, 93) if left else slice(0, 21)
    for level in (*steps,61,61,61):
        f = img.copy()
        f[:, :80] = level
        if not left:
            f = f[:, ::-1].copy()
        assert np.array_equal(tick(f)[side], ref[side])
    assert e.diag["dip_holds"] == 1

def test_persistent_gray_panel_resumes_promptly(screen):
    e, tick, img = screen
    panel = img.copy()
    panel[:, :80] = 32
    seq = [tick(panel)[83, 0] for _ in range(9)]
    assert seq[0] > 55 and seq[3] < 33
    assert seq == sorted(seq, reverse=True) and not e.diag["dip_fades"]

@pytest.mark.parametrize("level", [0, 12, 28])
def test_uniform_dark_is_not_a_local_panel(screen, level):
    e, tick, img = screen
    for _ in range(5):
        out = tick(img*0 + level)
    assert out.max() <= level and not e.diag["dip_holds"]

def test_static_after_black_never_dips_when_a_neighbor_joins(screen):
    e,tick,img = screen
    black = img * 0
    for _ in range(20):
        tick(black)
    scene = black + 20
    scene[:8,51:56] = 200
    scene[:8,56:60] = 42
    red = np.stack([tick(scene) for _ in range(9)])[:,53:57,0]
    assert red[0,1] >= 65 and red[-1,1] > 140
    assert (np.diff(red, axis=0) >= 0).all(), red

@pytest.mark.parametrize("split", [False, True])
def test_one_bright_desktop_capture_never_becomes_dip_anchor(screen, split):
    e,tick,img = screen
    black = img * 0
    if split:
        black[:,100:] = (85,60,35)
    for _ in range(20):
        baseline = tick(black)
    amber = black.copy()
    amber[:,:100 if split else 160] = (255,105,10)
    for frame in [amber] + [black] * 6:
        assert np.array_equal(tick(frame),baseline)
    assert tick(amber)[85,0] == 0
    assert tick(amber)[85,0] >= 180

def test_dark_confirm_on_static_desktop_has_deadline(screen):
    e,tick,img = screen
    for _ in range(20):
        tick(img*0)
    bright = img.copy()
    bright[:] = (255,105,10)
    assert tick(bright).max() == 0
    e._frame((e.capture.frame_count+1)/30,1/30)
    assert not any(e.dev.out[6:])
    e._frame((e.capture.frame_count+2)/30,1/30)
    assert e.dev.out[6] >= 180

@pytest.mark.parametrize("reverse", [True,False])
def test_focus_dark_steady_large_change_reaches_target_without_dip(screen, reverse):
    e,tick,img = screen
    blue = img.copy()
    blue[:] = (23,65,120)
    a,b = (blue,img*0+8) if reverse else (img*0+8,blue)
    for _ in range(20):
        ref = tick(a)
    e.capture.focus_serial += 1
    out = np.stack([tick(b) for _ in range(10)])
    assert np.array_equal(out[0],ref)
    assert np.abs(out[5]-out[-1]).max() <= 1
    assert (np.diff(out[:,51,2]) * (-1 if reverse else 1) >= 0).all()

def test_movie_and_disabled_guard_pass_first_color_from_black(screen):
    e,tick,img = screen
    amber = img.copy()
    amber[:] = (255,105,10)
    for full in (True,False):
        e.cfg.set("sync_protection",full)
        for _ in range(20):
            tick(img*0,full)
        assert tick(amber,full)[85,0] >= 180

@pytest.mark.parametrize("width,shade,deadline", [
    (160, (12,17,24), 2), (80, (11,15,20), 3), (80, (12,17,24), 3),
    (80, (17,17,17), 3), (25, (11,15,20), 5),
])
def test_system_window_fade_on_colored_background(screen,width,shade,deadline):
    e,tick,img = screen
    blue = img.copy()
    blue[:] = (76,190,255)
    for _ in range(20):
        start = tick(blue)
    pane = blue.copy()
    pane[:,:width] = shade
    e.capture.focus_serial += 1
    sent = np.stack([tick(pane) for _ in range(12)])
    assert np.array_equal(sent[0], start)
    if width < 160:
        assert np.all(sent[:,:21] == start[:21])
    green = sent[:,82,1]
    assert (np.diff(green) <= 0).all(), green
    assert green[deadline] - green[-1] <= .10*(start[82,1]-green[-1]), green

@pytest.mark.parametrize("shade", [(0,0,0), (14,14,14)])
def test_black_repaint_over_blue_still_held(screen,shade):
    e,tick,img = screen
    blue = img.copy()
    blue[:] = (76,190,255)
    for _ in range(20):
        start = tick(blue)
    pane = blue.copy()
    pane[:,:80] = shade
    e.capture.focus_serial += 1
    for f in [pane]*5 + [blue]*8:
        assert np.array_equal(tick(f),start)

def test_desktop_title_and_side_edges_confirm_separately(screen):
    e,tick,img=screen
    img[:] = (76,190,255)
    for _ in range(20):
        start = tick(img)
    dark = img.copy()
    dark[:] = (12,17,24)
    dark[:7] = (43,54,67)
    e.capture.focus_serial += 1
    states = np.stack([tick(dark) for _ in range(12)])
    distance = np.abs(states-states[-1]).max(axis=2)
    assert (np.diff(states[:,:,1],axis=0) <= 1).all()
    assert np.median(distance[4] / np.maximum(1, distance[0])) <= .10
    assert np.all(states[-1,:,1] < start[:,1])

def test_colored_pane_short_dip_preserves_opposite_popup_protection(screen):
    e,tick,img = screen
    img[:] = (76,190,255)
    for _ in range(20):
        start = tick(img)
    pane = img.copy()
    pane[:,:80] = (11,15,20)
    pane[:12,141:] = (25,36,46)
    e.capture.focus_serial += 1
    for _ in range(2):
        assert np.array_equal(tick(pane),start)
    pane[:12,141:] = img[:12,141:]
    for _ in range(10):
        sent = tick(pane)
        assert np.max(abs(sent[:24]-start[:24])) <= 2
    assert sent[82,1] < 10

@pytest.mark.parametrize("direction", [1, -1])
@pytest.mark.parametrize("offset", [-1, 0, 1])
@pytest.mark.parametrize("viewer_full", [False, True])
def test_translucent_viewer_focus_chroma(screen, direction, offset, viewer_full):
    # A foreground media viewer can replace a blue page with a grey overlay
    # at similar peak brightness. A simple drop in brightness misses this.
    e, tick, img = screen
    color = img.copy()
    color[:] = (49, 92, 146)
    viewer = img.copy()
    viewer[:] = (104, 113, 135)
    viewer[:,65:95] = (155,150,152)
    src,dst = (color,viewer) if direction > 0 else (viewer,color)
    for _ in range(20):
        start = tick(src, viewer_full and direction < 0)
    if offset == -1:
        e.capture.focus_serial += 1
        tick(src, viewer_full and direction < 0)
    sent = []
    for i in range(10):
        if i == offset:
            e.capture.focus_serial += 1
        sent.append(tick(dst, viewer_full and direction > 0))
    assert e.diag['switches'] == 1
    assert e._chroma_release is not None
    response=np.stack(sent)
    assert abs(response[3,36]-response[-1,36]).max() <= 3, response[:,36]
    assert abs(response[3,82]-response[-1,82]).max() <= 3, response[:,82]
    assert np.max(abs(response[-1]-start)) > 25

@pytest.mark.parametrize("case",["one-side","one-frame","duplicate","black","white","no-focus"])
def test_chroma_requires_confirmed_bilateral_focus_switch(screen, case):
    e,tick,img = screen
    color = img.copy()
    color[:] = (49, 92, 146)
    for _ in range(18):
        ref=tick(color)
    target = color.copy()
    target[:] = (104,113,135)
    if case == "one-side":
        target[:,80:]=color[:,80:]
    elif case in ("black","white"):
        target.fill(0 if case=="black" else 255)
    if case != "no-focus":
        e.capture.focus_serial+=1
    first=tick(target)
    if case != "no-focus":
        assert np.array_equal(first,ref)
    if case=="duplicate":
        e._frame((e.capture.frame_count+1)/30,1/30)
    else:
        second=tick(color if case=="one-frame" else target)
        if case != "no-focus":
            assert np.array_equal(second,ref)
    assert e._chroma_release is None

@pytest.mark.parametrize('opposite', [False, True])
@pytest.mark.parametrize('opening', [False, True])
@pytest.mark.parametrize('zoom', [False, True])
def test_halfscreen_window_motion(screen, opposite, opening, zoom):
    e, tick, img = screen
    bg = np.full_like(img, (27,36,49))
    fg = np.full_like(img, (49,92,146))
    def frame(progress):
        f = bg.copy()
        w,h = (round(80*progress),round(66*progress)) if zoom else (80,66)
        f[66-h:,:w] = np.rint(bg[66-h:,:w]*(1-progress)+fg[66-h:,:w]*progress)
        return f[:,::-1].copy() if opposite else f
    for _ in range(20):
        start = tick(frame(0 if opening else 1))
    e.capture.focus_serial += 1
    sent=[]
    for i in range(10):
        p=min(1., (i+1)/4)
        f=frame(p if opening else 1-p)
        if i in (1,2): # simultaneous two-frame popup on the other side
            f[:11,slice(0,16) if opposite else slice(144,160)] = 245
        sent.append(tick(f))
    assert e._motion_release is not None
    sent=np.stack(sent)
    order=e.layout.perm
    side=e.layout.pos[order,0]
    mask=(side >= .55 if opposite else side <= .45)
    other=(side <= .45 if opposite else side >= .55)
    assert not e._motion_release[2][order][other].any()
    assert np.abs(sent[:,other] - start[other]).max() <= 2
    diff=np.abs(sent-sent[-1]).max(axis=2)
    full=np.abs(start-sent[-1]).max(axis=1)
    assert (full[mask]>20).all()
    assert (diff[3,mask]<=full[mask]*.5).mean() > .8
    assert (np.diff(sent[:,mask,1],axis=0)*(1 if opening else -1) >= -1).all()

@pytest.mark.parametrize('case',['reversal','repeat','single','small','white','gray','black','no-focus','fullscreen','off'])
def test_no_window_motion_without_confirmation(screen, case):
    e,tick,img=screen
    img[:]=(27,36,49)
    if case=='off':
        e.cfg.set("sync_protection",False)
    for _ in range(20):
        start=tick(img,case=='fullscreen')
    if case!='no-focus':
        e.capture.focus_serial+=1
    for i in range(3):
        p=[1,2,1][i] if case=='reversal' else 3 if case=='single' else i+1
        f=img.copy()
        f[:,:18 if case=='small' else 80]=(27+p*5,36+p*14,49+p*24)
        if case in ('white','gray','black') and i==2:
            f[:,:80]={'white':255,'gray':92,'black':0}[case]
        if case=='repeat' and i==2:
            e.capture.frame=f
            e._frame((e.capture.frame_count+1)/30,1/30)
        else:
            tick(f,case=='fullscreen')
        assert e._motion_release is None

@pytest.mark.parametrize('opening',[True,False])
@pytest.mark.parametrize('late',[True,False])
def test_photo_focus_confirmed_despite_late_fullscreen(screen, opening, late):
    e,tick,img=screen
    blue=np.full_like(img,(49,92,146))
    blue[:,:50]=(34,76,183)
    blue[:,98:]=(67,110,165)
    gray=np.full_like(img,(104,113,135))
    gray[:,64:96]=(155,150,152)
    a,b=(blue,gray) if opening else (gray,blue)
    for _ in range(20):
        start=tick(a,not opening)
    if not late:
        e.capture.focus_serial+=1
    first=tick(b,not opening if late else opening)
    if late:
        e.capture.focus_serial+=1
    confirmed=tick(b,opening)
    assert e._quick_chroma(e._tick_time)
    for _ in range(12):
        end=tick(b,opening)
    total=np.abs(end-start).max(axis=1)
    change=np.abs(confirmed-end).max(axis=1)
    eligible=total>25
    assert np.count_nonzero(eligible)>40
    assert np.median(change[eligible]/total[eligible]) < .5
