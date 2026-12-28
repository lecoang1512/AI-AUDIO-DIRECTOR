# Changelog

All notable changes to **AI Audio Director** are documented in this file.
The project follows [Semantic Versioning](https://semver.org/) and
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) conventions.

## [0.5.0] - 2026-12-28

### Changed / Performance — SFX luôn tổng hợp bằng code & dày hơn; preview khi chỉnh sửa nhanh, mượt, kéo playhead liền tay

- **SFX 100% tổng hợp bằng code theo ngữ cảnh — KHÔNG dùng thư viện**: bỏ hẳn việc
  tìm SFX trong Audio Library (`sfx_selector.plan_sfx`); mọi clip A4/A6 đều được
  `app/audio/sfx_synth.py` tạo mới từ ngữ cảnh (nhóm + từ khoá + cường độ + thời
  điểm + variant → recipe + seed cố định). Thư viện giờ chỉ dùng cho nhạc nền
  (A3) và môi trường (A5). Bỏ ô bật/tắt trong Settings và khoá `synth_sfx` trong
  config (luôn bật).
- **SFX dày và đều hơn**:
  - thêm nguồn ứng viên: đổi cung bậc cảm xúc/tâm trạng giữa các cảnh; nhấn mạnh
    câu nói quan trọng và mở đầu đoạn hội thoại mới từ transcript; motion peak hạ
    ngưỡng 0.45→0.35, khoảng cách tối thiểu 2.5→1.8 s; key moment điện ảnh
    importance ≥ 0.55 (trước 0.62);
  - ngân sách × 2 (`SFX_BUDGET_MULTIPLIER = 2.0`, cinematic tối thiểu 5 clip),
    khoảng cách tối thiểu giữa 2 SFX 0.7→0.5 s (`SFX_MIN_GAP_SECONDS`);
  - **điểm nhấn nhẹ theo nhịp (density fill)** cho preset có mật độ ≥ 0.3: cách
    đều ~4–8 s chọn recipe theo cảm xúc cảnh (funny → boing, suspense → suspense,
    sad/dramatic → swell, happy → chime, còn lại → whoosh) — video ít chuyển động
    / không có lời thoại vẫn có SFX liền mạch;
  - không bao giờ đè clip SFX khác trên cùng track (QC không còn cảnh báo
    overlap_no_crossfade).
- **Render nhanh hơn nhiều** (`app/audio/loudness.py`, `app/audio/mixer.py`):
  - loại trùng: K-weighting tính một lần cho mỗi tín hiệu (`measure()` dùng chung
    `_prefix_energy` cho integrated / short-term / LRA);
  - `true_peak_db` chuyển sang lọc đa pha (polyphase `np.convolve`, 4× oversampling)
    — cùng kết quả, nhanh ~3,6×;
  - **cache stem theo track** (LRU trong bộ nhớ, giới hạn 192 MB): track không đổi
    thì không render lại; tắt/bật M/S chỉ mix lại (không render track nào); sửa
    clip trên A4 chỉ render lại A4. Đo trên video 30 s: 7,2 s → ~1,2–3 s mỗi lần
    nghe lại; track không có clip bị bỏ qua hẳn.
- **Preview khi chỉnh sửa không "load lại" video**: auto preview bỏ bước mux MP4
  (`render_preview_video(mux=False)` — player phát WAV + khung hình OpenCV);
  thêm `VideoPreview.swap_audio()` chỉ đổi WAV bản mix, giữ nguyên reader khung
  hình đang mở (không nháy hình, không mở lại video).
- **Playback & kéo playhead mượt hơn**:
  - `FrameReader` giải mã rồi **thu nhỏ khung hình** về tối đa 960 px cho preview
    (trước đây chuyển nguyên frame 4K sang QImage/QPixmap mỗi 33 ms → lag);
  - kéo playhead (bấm giữ + kéo) ở **bất kỳ đâu trên timeline** — thước thời gian,
    đường playhead hay vùng trống — đều tua; nhiều yêu cầu seek liên tiếp được gộp
    lại, chỉ giải mã khung hình mới nhất (~70 ms/lần).
- Kiểm thử: +4 test (130 tổng): `measure()` khớp các hàm lẻ + tín hiệu ngắn,
  `FrameReader`/`open_video_reader` thu nhỏ theo `max_width`, stem cache (M/S
  không render lại track, sửa 1 track chỉ render track đó, kết quả cache trùng
  khớp bản không cache), SFX không bao giờ lấy từ thư viện dù thư viện có SFX;
  cập nhật test ngân sách SFX và test thư viện rỗng.

## [0.4.9] - 2026-12-28

### Fixed — nút M ở A1/A2 tắt/bật tiếng gốc video như một nhóm; sau Generate không phát nhầm âm thanh gốc

- **Nút M ở A1 hoặc A2 = tắt/bật tiếng gốc của video (cả hai dòng)**: trước đây
  sau Generate, dòng A1 đã tắt sẵn (vì đang dùng giọng đã xử lý A2); bấm M ở A1
  lại *bật ngược* giọng gốc chưa xử lý → nghe thấy tiếng gốc của video dù tưởng
  đã tắt. Giờ bấm M ở một trong hai dòng:
  - đang có tiếng → tắt cả A1 + A2 (`dialogue_enabled=False`), bản mix chỉ còn
    nhạc A3, hiệu ứng A4, môi trường A5, lớp điện ảnh A6;
  - đang tắt cả hai → bật lại tiếng gốc (A2 nếu bật tăng cường giọng, ngược lại A1).
  Ô “Dùng tiếng gốc của video” trong Properties luôn khớp; trạng thái lưu trong
  `.aadproj` (`design.stats.dialogue_enabled` + `track.muted`).
- **Sau Generate Sound Design không còn phát nhầm âm thanh gốc**: preview chuyển
  sang khung hình không tiếng “Đang render bản mix…” (trước đây nạp bản WAV âm
  thanh gốc của video, bấm Play ngay trong lúc render sẽ nghe tiếng gốc); khi
  render xong, nút Play phát bản mix WAV (tôn trọng M/S).
- **Mở lại dự án đã có thiết kế**: tự render và phát bản mix thay vì nạp âm thanh
  gốc của video (trước đây phải bấm Render Preview mới nghe được bản mix).
- Hint dưới timeline ghi rõ “M ở A1/A2 = tắt/bật tiếng gốc video”.
- Kiểm thử: +1 test (nhóm mute A1/A2: mặc định A2 phát/A1 tắt → tắt nhóm thì
  `active_stems` không còn A1/A2 nhưng vẫn có A3–A6 → bật lại thì A2 phát, A1 vẫn
  tắt) → tổng **126 test**.

## [0.4.8] - 2026-12-28

### Added — SFX tự tổng hợp bằng code theo ngữ cảnh (không phụ thuộc thư viện)

- **SFX không còn phụ thuộc vào thư viện**: khi Generate Sound Design (hoặc
  Regenerate Section A4/A6) gặp một khoảnh khắc cần hiệu ứng (chuyển cảnh, impact,
  nhấn mạnh cảm xúc, ui/pop, motion peak, cinematic key moment…) mà thư viện SFX
  không có âm phù hợp, engine **tự tổng hợp SFX bằng code** từ ngữ cảnh (nhóm +
  từ khoá + cường độ + thời điểm → recipe + seed cố định) thay vì bỏ qua đề xuất.
  Thư viện vẫn được ưu tiên khi có âm khớp.
- 14 recipe tổng hợp thuần numpy (`app/audio/sfx_synth.py`): whoosh, swipe, riser
  (chuyển cảnh); impact, boom, hit (va chạm); pop, click, boing, chime, glitch
  (UI/hài/thông báo); thud (bước chân/đồ vật); suspense, swell (cảm xúc). Tất cả
  offline, 48 kHz stereo 24-bit, peak −3 dBFS, không dùng mẫu/âm thanh bên thứ ba
  (không vấn đề bản quyền).
- File tổng hợp được ghi một lần vào
  `~/.ai_audio_director/generated/sfx/sfx_<recipe>_<seed>.wav` và dùng lại (cùng
  ngữ cảnh → cùng âm thanh; không ghi lại mỗi lần Generate). Clip nằm trên A4/A6
  với `source_kind="synth"`, tên "<recipe> (tự tổng hợp)", lý do ghi rõ
  "SFX tự tổng hợp bằng code theo ngữ cảnh (…)".
- Hòa trộn / QC / xuất gói: mixer và QC kiểm tra file SFX tổng hợp như asset
  thường; gói xuất chép file tổng hợp vào `Assets/`; `assets_licensing.json` và
  báo cáo (mục 7 "Âm thanh & bản quyền") ghi giấy phép "Tự tổng hợp bằng code —
  không dùng tác phẩm bên thứ ba".
- Thống kê thiết kế có `synth_sfx_clips`; ghi chú đạo diễn âm thanh báo số SFX đã
  tổng hợp.
- **Settings → Paths & Data → "Hiệu ứng âm thanh (SFX)"**: bật/tắt ô "Tự tổng hợp
  SFX bằng code theo ngữ cảnh khi thư viện không có âm phù hợp" (mặc định bật; lưu
  `config.json` → `synth_sfx`; biến môi trường `AAD_SYNTH_SFX=0` để tắt). Khi tắt,
  hành vi cũ trở lại (bỏ qua đề xuất + ghi chú thiếu âm).
- Kiểm thử: +9 test (8 test `tests/test_sfx_synth.py`: chọn recipe theo ngữ cảnh,
  mọi recipe render sạch — finite, peak −3 dBFS, không DC, không click đầu/cuối,
  đúng dải thời lượng; âm trầm/cao đúng họ; tất định theo seed; ghi/reuse WAV
  48 kHz stereo 24-bit; đường dẫn thư mục; + 1 test tích hợp trong `test_design`:
  thư viện rỗng → SFX A4 tổng hợp → render → QC PASS → gói xuất có file trong
  `Assets/` + giấy phép tổng hợp; test thư viện rỗng cũ được cập nhật). Tổng
  **125 test**.

## [0.4.7] - 2026-12-27

### Added — xuất video hoàn chỉnh (480p–4K, 10–80 Mbps) + trang mở đầu với dự án đã lưu

- **Xuất luôn video hoàn chỉnh trong hộp thoại Export** (`Ctrl+E`): tick ô
  “Xuất luôn video hoàn chỉnh (video gốc + bản mix cuối → MP4 H.264/AAC)”, chọn
  **độ phân giải** 480p / 720p / 1080p / 1440p (2K) / 2160p (4K) và kéo **thanh
  trượt bitrate 10–80 Mbps** (mặc định 1080p · 12 Mbps). Hộp thoại hiện dung lượng
  ước tính theo độ dài video. File được ghi vào
  `Final_Video/<tên dự án>_<độ phân giải>_<bitrate>Mbps.mp4` trong gói xuất, kèm
  dòng mô tả trong `README_EXPORT.md` và `export_manifest.json`
  (`counts.final_video`). Hình lấy từ video gốc (scale lanczos, giữ tỉ lệ, chiều
  rộng làm tròn số chẵn, `libx264 -preset medium`, `-b:v`/`-maxrate` = bitrate đã
  chọn, `yuv420p`, `+faststart`), tiếng là bản mix cuối đã mastering (AAC 320 kbps,
  48 kHz, stereo). Mã hoá chạy bằng `ffmpeg` bên ngoài (như mọi bước khác của app).
- **Trang mở đầu (Start page) trước khi vào editor**: app mở ra danh sách **dự án
  đã lưu** (các dự án mở/lưu gần đây — lưu trong `config.json` → `recent_projects`
  — trước, sau đó là các file `.aadproj` khác trong `~/.ai_audio_director/projects`,
  kèm tên video, thời điểm sửa). Nút **“＋ Dự án mới”** và **“Mở dự án khác…”**;
  nhấp đúp một dự án (hoặc chọn rồi bấm **“Mở dự án đã chọn”** / Enter) để mở.
  Phải tạo dự án mới hoặc mở dự án cũ thì mới vào phần edit. Nút **“Trang dự án”**
  trên thanh công cụ / menu File để quay lại trang mở đầu (hỏi lưu nếu có thay đổi
  chưa lưu). Dự án được ghi nhớ mỗi lần Lưu / Lưu thành / Mở.
- Module mới: `app/exporters/video_export.py` (chuẩn hoá độ phân giải, kẹp bitrate
  10–80, ước lượng dung lượng, đặt tên file, gọi ffmpeg), `app/core/recent.py`
  (tóm tắt dự án, gom danh sách, ghi nhớ dự án gần đây), `app/ui/start_page.py`
  (giao diện trang mở đầu).
- Kiểm thử: +6 test (3 test xuất video thật bằng ffmpeg: helper, gói xuất có
  `Final_Video/*.mp4` kiểm bằng ffprobe đúng 480p / H.264 / AAC 48 kHz stereo /
  thời lượng, gói không chọn video thì `Final_Video/` rỗng; 3 test recent projects:
  ghi nhớ/khử trùng lặp, thứ tự danh sách, lưu vào config) → tổng **116 test**.

## [0.4.6] - 2026-12-27

### Added / Changed — nghe rõ từng dòng A1–A6, tự render bản mix, so sánh giọng gốc / đã xử lý

- **Nút M (tắt/bật) và S (nghe riêng) cho từng dòng A1–A6 trên timeline**: bấm trực
  tiếp trong cột tên track; trạng thái lưu ở `design.tracks[i].muted/solo` (nằm
  trong file `.aadproj`, mixer đã tôn trọng mute/solo khi render). Clip của dòng bị
  tắt/chế độ nghe riêng được làm mờ để thấy ngay dòng nào đang nghe được. Bấm M/S
  không làm mất lựa chọn clip.
- **Tự động render bản mix (nghe thử)**: sau khi **Generate Sound Design** và sau
  mỗi lần sửa thiết kế (bật/tắt/nghe riêng dòng, sửa/xoá clip, đổi cài đặt âm
  thanh gốc / thiết kế), app tự render lại bản mix trong nền và phát từ đúng vị trí
  playhead hiện tại (`VideoPreview.load(..., start_ms=…)`). Trước đây sau Generate,
  nút Play chỉ phát **âm thanh gốc của video**; giờ Play phát **bản mix** (nhạc nền
  A3, SFX A4, môi trường A5, giọng A1/A2…). Render tự động không chuyển sang thẻ
  Báo cáo.
- **Báo cáo nghe thử giọng** (panel Properties, dưới hai nút Nghe giọng): sau khi
  bấm, hiện LUFS trước → sau, nền ồn trước → sau, lọc ù (Hz), mức tăng/giảm dB và
  cho biết bản mix đang dùng **A1 (giọng gốc)** hay **A2 (giọng đã xử lý)**; cảnh
  báo nếu ô "Tăng cường giọng nói bằng AI" / "Dùng tiếng gốc của video" đang tắt.
- **"Nghe giọng đã xử lý" luôn chạy chuỗi xử lý** kể cả khi ô "Tăng cường giọng nói
  bằng AI" đang tắt (trước đây trả lại âm thanh y nguyên → nghe giống hệt giọng
  gốc). `preview_voice_audio` trả thêm `voice_enabled`, `dialogue_enabled`,
  `used_in_mix`.
- Ghi chú: đổi Preset / bấm "Áp dụng âm thanh gốc" sẽ đồng bộ lại A1/A2 theo ô
  "Tăng cường giọng nói bằng AI"; M/S bật tay trên A1/A2 được giữ nguyên cho tới
  khi bấm "Áp dụng âm thanh gốc".
- Tests: 110 (kiểm tra cờ `used_in_mix` và việc ép chạy chuỗi xử lý giọng).

## [0.4.5] - 2026-12-27

### Changed — playback UX: focus-scoped shortcuts, J/K/L, draggable playhead, voice preview from playhead

- **Phím tắt chỉ tác động vùng đang chọn**: `MainWindow.eventFilter` trả focus khỏi ô
  nhập liệu (ô tìm kiếm Audio Library, spin box…) khi nhấp chuột sang vùng khác;
  `SimpleTimeline` và `VideoPreview` nhận focus khi nhấp vào. `Space` (phát/tạm
  dừng), `J` (tua ngược), `K` (dừng), `L` (tốc độ 2×) được xử lý trong
  `MainWindow.keyPressEvent` nên chỉ hoạt động khi focus không nằm trong ô nhập liệu.
- **Tua ngược J**: bấm = lùi 5 giây, giữ J = lùi liên tục 2 giây mỗi 180 ms (dừng khi
  thả phím / rời cửa sổ). **K** = tạm dừng phát. **L** = bật/tắt tốc độ 2×
  (`QMediaPlayer.setPlaybackRate` hoặc đồng hồ tường ×2), có nhãn “2×” cạnh thời gian.
- **Kéo thanh playhead trên timeline**: bấm/kéo trên thước thời gian hoặc kéo trực
  tiếp đường playhead để tua liên tục (giãn cách 40 ms để không nghẽn giải mã frame).
- **“Nghe giọng gốc” / “Nghe giọng đã xử lý”** bắt đầu từ vị trí playhead hiện tại
  trên timeline (30 giây kể từ đó) thay vì luôn từ đầu video:
  `ProjectManager.preview_voice_audio(start_seconds=…)`.
- **Đồng bộ phát ↔ timeline ↔ hình**: `VideoPreview` phát `positionChanged(0)` khi
  nạp/xoá/dừng media, `pause()` chốt đúng vị trí dừng và phát `positionChanged`;
  `FrameReader` / `FFmpegFrameReader` nhảy thẳng tới frame hiện tại khi tụt quá
  `max_reads` (giải mã chậm hoặc tốc độ 2×) để hình luôn khớp playhead/âm thanh.
- Tests: 110 (test `preview_voice_audio` với `start_seconds`, cắt đúng đoạn và kẹp
  khi vượt quá cuối video).

## [0.4.4] - 2026-12-27

### Fixed — packaged app could not decode video frames (OpenCV videoio missing in bundle)

- **Symptom (v0.4.3 `.app`)**: preview showed “Không giải mã được hình video — vẫn phát
  được âm thanh” and *Analyze Video* fell back to a single scene (environment
  “chưa rõ”), although audio/ffmpeg worked. Cause: inside the PyInstaller bundle
  OpenCV's video decoder (`cv2.VideoCapture`) could not open files (its FFmpeg
  videoio libraries were not bundled / not loadable), while `cv2` core functions
  still imported.
- **FFmpeg frame-reader fallback** (`app/video/ffmpeg_frames.py`): `FFmpegFrameReader`
  decodes frames through an `ffmpeg` subprocess (raw RGB24 pipe, fast input seek,
  sequential playback) with the same API as `FrameReader`.
  `app.video.frame_reader.open_video_reader()` tries OpenCV first and falls back to
  FFmpeg; `FrameReader.open()` now also verifies that a frame really decodes and
  records the failure reason (`last_error`).
- **Scene analysis / frame sampling fallbacks** (`app/video/scene_detector.py`):
  `analyze_visuals()`, `grab_frames()`, `frame_jpeg_bytes()` and `save_thumbnail()`
  fall back to FFmpeg-pipe decoding + numpy statistics (`app/video/imgproc.py`)
  when OpenCV videoio is unavailable — so scene cuts, motion curve, heuristic
  features and thumbnails still work in the packaged app.
- **`app/video/features.py`**: `frame_features()` uses numpy helpers when `cv2`
  cannot be imported.
- **PyInstaller spec**: `collect_all("cv2")` + sibling `opencv_python*.libs`
  binaries are bundled explicitly (no `cv2/qt` plugins), so OpenCV's video
  decoder should also work directly in new builds.
- **Diagnostics**: *Help → Chẩn đoán giải mã video…* shows (and copies) OpenCV /
  FFmpeg / reader status for the current video; also written to
  `<AAD_HOME>/logs/diagnostics.txt`.
- **Tests**: +6 (now 110) — FFmpeg frame reader, fallback reader selection,
  scene detection without OpenCV, frame/JPEG/thumbnail fallback, feature fallback,
  numpy HSV ranges.

## [0.4.3] - 2026-12-27

### Added — macOS .dmg installer, real app icon (macOS + Windows)

- **App icon files** generated from `assets/icons/app_icon.svg`:
  `assets/icons/app_icon.icns` (macOS, 16–1024 px PNG chunks) and
  `assets/icons/app_icon.ico` (Windows, 16–256 px), reproducible with
  `python scripts/make_icons.py` (ImageMagick `convert` + Pillow).
- **PyInstaller spec** (`packaging/AI-Audio-Director.spec`): the macOS `.app`
  bundle uses `app_icon.icns` (Finder/Dock/Mission Control icon), the Windows
  `.exe` uses `app_icon.ico`; macOS bundle category `public.app-category.video`.
- **macOS DMG**: `scripts/build_macos.sh` now also creates
  `dist/AI-Audio-Director-macOS.dmg` containing `AI Audio Director.app` plus an
  `Applications` shortcut (drag & drop install). The Release workflow uploads it
  with the macOS artifact and attaches it to the release when the optional macOS
  runner succeeds.
- **Windows installer** (`packaging/windows_installer.iss`): installer icon =
  `app_icon.ico`.

### Not verified in the development sandbox

- `hdiutil`/PyInstaller bundling on macOS cannot run in the Linux sandbox; the
  icon files were verified by reading them back with Pillow (all sizes present),
  and `scripts/build_macos.sh` was syntax-checked with `bash -n`. 104 tests pass.

## [0.4.2] - 2026-12-27

### Added — Windows installer (.exe) + easier macOS launch

- **Windows installer** built with **Inno Setup 6** (`packaging/windows_installer.iss`,
  `scripts/build_windows_installer.ps1`): per-user install (no UAC prompt) to
  `%LOCALAPPDATA%\Programs\AI Audio Director`, Start-Menu shortcut, optional desktop
  shortcut, uninstaller, launches the app at the end. Output:
  `dist\AI-Audio-Director-Setup-<version>.exe`. `scripts/build_windows.ps1` calls it
  automatically when Inno Setup is installed, and the GitHub **Release** workflow
  installs Inno Setup on the `windows-latest` runner and attaches
  `AI-Audio-Director-Setup-<X.Y.Z>.exe` to every release (the portable
  `AI-Audio-Director-Windows.zip` is still published). If the installer build fails
  the portable zip still ships.
- **`scripts/run_macos.command`**: double-click in Finder to start the source
  installation (`python -m app.main` inside `.venv`) — the copy that can
  self-update from GitHub Releases.
- **Docs**: `docs/BUILD.md` — step-by-step "Cài trên macOS" guide (run from source,
  or build the `.app`), Windows installer instructions, updated asset table.

### Not verified in the development sandbox

- Inno Setup compilation and the PowerShell installer script run for the first time
  on the GitHub `windows-latest` runner (no Windows / PowerShell / Inno Setup in
  the sandbox). The workflow YAML and the `.command` script were syntax-checked;
  104 automated tests still pass.

## [0.4.1] - 2026-12-27

### Fixed — release no longer blocked when the macOS CI runner is unavailable

- **Release workflow** (`.github/workflows/release.yml`): the **Publish GitHub Release**
  job now depends only on the Windows build (`needs: [build-windows]`), so the
  GitHub Release (source zip + Windows zip) is published even when the optional
  macOS build job cannot get a runner. The macOS job is marked `continue-on-error`
  and its artifact is attached only when it exists. (First run of v0.4.0: the
  Windows build passed, the macOS job was never assigned a runner and the release
  was skipped.)
- **Docs**: `docs/BUILD.md` and README describe the optional macOS CI build and the
  local `scripts/build_macos.sh` alternative.

## [0.4.0] - 2026-12-27

### Added — GitHub packaging, release workflow and in-app updates

- **In-app updater** (`app/core/updater.py`, Qt-free): compares `app/version.py`
  with the latest GitHub Release of the configured repo (`owner/AI-AUDIO-DIRECTOR`).
  For a source installation it downloads the release asset
  `AI-AUDIO-DIRECTOR-v<X.Y.Z>-source.zip`, rejects path traversal, skips `.git`,
  `.venv` and `.env` / `.env.*` (except `.env.example`), copies the rest over the
  project folder, runs `pip install -r requirements.txt` (best effort) and the app
  restarts. Packaged builds open the release page instead.
- **UI**: *Help → Check for Updates…*; optional silent check ~2.5 s after start-up
  (`auto_check_updates`); Settings → *Paths & Data* → **Cập nhật từ GitHub**
  (`update_repo`, `auto_check_updates`); env overrides `AAD_UPDATE_REPO`,
  `AAD_AUTO_CHECK_UPDATES`; local config persists both fields.
- **PyInstaller packaging**: `packaging/launcher.py`,
  `packaging/AI-Audio-Director.spec` (one-folder; `.app` bundle on macOS; assets
  bundled; FFmpeg stays external), `requirements-build.txt`,
  `scripts/build_macos.sh`, `scripts/build_windows.ps1`.
- **GitHub Actions `Release` workflow** (`.github/workflows/release.yml`): pushing
  a `v*` tag runs the tests, builds the Windows zip and macOS `.app` zip, creates
  `AI-AUDIO-DIRECTOR-<tag>-source.zip` and publishes a GitHub Release with all
  three assets.
- **Docs**: `docs/BUILD.md` (GitHub setup, local builds, release flow, in-app
  updates, build troubleshooting), README sections, `.env.example` update entries.

### Tests

- 104 tests (new `tests/test_updater.py`: version compare, repo normalisation,
  release/asset parsing, zip-slip-safe apply, `.env`/`.venv` protection, download
  and apply flow, update config from env/local file).
- The PyInstaller builds and the GitHub Release workflow are **not run in the
  development sandbox**; they are executed for the first time on GitHub Actions /
  the user's machines.

## [0.3.0] - 2026-12-27

### Fixed — first real GUI run on macOS (4K H.264 video)

- **"Nghe giọng gốc / giọng đã xử lý" NameError**: `_on_voice_preview_ready` referenced
  the lambda parameter `processed`; `preview_voice_audio()` now returns `processed`
  and the status line uses it.
- **Video preview rewritten** (`VideoPreview`): frames are decoded in software with
  OpenCV (`app/video/frame_reader.py`, new `FrameReader`) and displayed in a `QLabel`;
  sound is a plain WAV played audio-only through Qt Multimedia. This removes the
  macOS VideoToolbox decoder spam on 4K H.264/HEVC footage (`vt decoder cb: output
  image buffer is null … No frame decoded?`) and makes the preview clock reliable.
  - `ProjectManager.preview_source_audio()` extracts (and caches) the original audio
    of the video as 48 kHz/16-bit WAV (`io.extract_audio_wav`, new).
  - `render_preview_video()` now also reports `audio_path` and `video_path`.
- **Preview ↔ timeline sync**: the audio clock drives `positionChanged` every 33 ms →
  the timeline playhead and waveform follow playback; clicking the ruler / a scene
  row seeks the preview (sound + frame) to the same time.
- **Stop / toggle for every audio preview**: new **■ Dừng phát** button in the right
  panel (`stopAudioRequested`); clicking the same "Nghe giọng gốc", "Nghe giọng đã
  xử lý", "Nghe thử clip" or library ▶ button while it is playing stops it; starting
  the video preview stops any audio preview and vice-versa.
- **Interactive timeline**: drag a clip body to move it, drag its left/right edge to
  shorten or extend it (`compute_drag_edit` in `app/timeline/engine.py`; left-edge
  trims also advance `in_point` so the audio stays aligned). Works for A1–A6; edits
  are emitted as `clipEdited` and applied through the same path as the right panel.
  Clip fields are now editable for dialogue clips too.
- **Properties panel no longer clipped**: horizontal scrollbar disabled, the scroll
  content is pinned to the viewport width, combos/spin boxes use compact width
  policies, so labels/buttons are never cut off. Window opens sized to the available
  screen with smaller minimum sizes.

### Tests

- 91 tests (new: `compute_drag_edit` trim/move semantics, `FrameReader`, voice preview
  `processed` flag, cached `preview_source_audio`, preview `audio_path`/`video_path`).

## [0.2.1] - 2026-12-27

### Fixed — macOS startup crash in timeline painting

- Fixed `SimpleTimeline.paintEvent` calling `QPainter.fillRect(x, y, w, h)` without a
  colour. PySide6 has no 4-argument `fillRect` overload, so the track-colour bar raised
  `TypeError` on every repaint and left the painter active; Qt then aborted the process
  (`QBackingStore::endPaint() called with active painter` → `Fatal Python error:
  Segmentation fault`) as soon as the window was first shown on macOS.
- Both custom-painted widgets (`SimpleTimeline`, `WaveformWidget`) now always call
  `QPainter.end()` in a `finally` block and balance `save()/restore()`, so a Python
  error during painting can no longer crash the application.

## [0.2.0] - 2026-12-26

### Changed — simplified desktop UI + Vietnamese scene/report content

- **Simplified UI for reliability**: the custom interactive timeline was replaced by a
  read-only, click-to-select overview (`SimpleTimeline`) whose clips are clipped to the
  content area, so they can never overdraw the A1–A6 track labels (fixed the reported
  overlap bug), plus a standard clip table. Editing happens in the right-hand panel
  (start / duration / volume / fade in / fade out) — no drag/trim/dropdown/zoom/scroll
  controls to break. Removed from the UI: Director-mode decisions, Regenerate Section,
  Undo/Redo, Duplicate/Split/Replace-asset, pitch/intensity/loop/in-point fields and
  Preview Track. Those engine features remain available through the CLI except
  regenerate (CLI has no regenerate command).
- **New "Âm thanh gốc của video" (original video audio) controls**: turn the video's
  original dialogue on/off, toggle AI voice enhancement, set the dialogue volume
  (−24…+12 dB), and preview original vs enhanced voice. Stored in `design.stats`
  (`dialogue_enabled`, `dialogue_gain_db`) and preserved across Generate / Regenerate.
- **Vietnamese content**: scenes tab, sound-plan tab, design + QC reports, clip reasons,
  director notes and QC messages are now in Vietnamese (new `app/core/labels_vi.py`);
  CLI commands and technical identifiers stay English.
- Reports exported in the Premiere package are Vietnamese as well (file names and JSON
  keys unchanged).

### Engine

- New `sound_designer.apply_dialogue_settings(project, dialogue_enabled, voice_enabled,
  dialogue_gain_db)`; `sync_dialogue_clips` now also mutes A2 when voice enhancement is off.
- `ProjectManager.generate_design` keeps the dialogue on/off + volume settings across
  regenerations.
- New test for original-audio controls (89 tests total).

## [0.1.0] - 2026-12-26

First public milestone (0.1.0): a working headless sound-design engine + CLI, a
Premiere-ready exporter, a PySide6 desktop interface (implemented, runtime
verification pending on a real Qt display) and the project documentation.

### Added

- **Shared project data model** (`app/core/models.py`) serialised to a single
  human-readable `*.aadproj` JSON file: video info, scene/transcript analysis,
  6-track sound design (A1 dialogue, A2 voice processing, A3 music, A4 SFX,
  A5 ambience, A6 cinematic layers), ducking, mastering and voice settings.
- **Video understanding** (`app/video`, `app/engines/video_analyzer.py`):
  ffprobe metadata, OpenCV scene-cut detection + motion curve, frame sampling
  (3 frames/scene), thumbnails, audio speech-activity profile, optional AI
  vision analysis, optional LLM emotional-arc pass, emotion heuristics and a
  content-addressed analysis cache.
- **Speech & transcript analysis** (`app/engines/transcript_analyzer.py`):
  optional OpenAI-compatible Whisper API or local `faster-whisper`,
  sentence splitting, emphasis / key-statement scoring, pause-aware timing.
- **AI Music Director** (`app/engines/music_director.py`): mood/energy scene
  matching against the user's own library, crossfaded placement, crossfaded
  looping, dialogue ducking, silence-aware skipping, LLM music hints.
- **AI Sound Effect Designer** (`app/engines/sfx_selector.py`): transition
  whooshes, AI vision `sfx_moments`, LLM `sfx_hints`, motion peaks, comedic
  accents, cinematic risers + impacts on key moments, density budget
  (`max_sfx_per_minute`), de-duplication and per-clip rationale.
- **AI Ambient Sound Designer** (`app/engines/ambient_designer.py`):
  environment → ambience keyword mapping (forest, city, office, restaurant,
  beach, factory, rain, night, wind, indoor/outdoor), crossfaded looping beds.
- **Voice enhancement chain** (`app/audio/voice_enhancer.py`): clipping
  detection, high-pass, automatic 50/60 Hz hum notch (fundamental + harmonics),
  spectral noise reduction, de-esser, corrective EQ, compressor, dialogue-bus
  loudness normalisation and safety limiter, with before/after report.
- **Audio engine** (`app/audio`): pure-NumPy DSP (frequency-domain filters,
  STFT/ISTFT, look-ahead limiter, fades, equal-power loop fill, gain
  automation, ducking curve), ITU-R BS.1770-4 loudness + EBU Tech 3342 LRA +
  4× oversampled true-peak, phase-vocoder pitch shift, FFmpeg-based decoding,
  16/24/32-bit PCM WAV writer/reader.
- **Multitrack mixer & mastering** (`app/audio/mixer.py`): per-track stem
  rendering, dialogue-first ducking of music / ambience / SFX / cinematic
  layers, solo/mute, loudness-target normalisation with true-peak limiter
  iterations, pre-master + final loudness reports, cached processed dialogue.
- **Audio library** (`app/audio/library.py`): SQLite database with automatic
  metadata (duration, BPM estimate, energy, loudness, category, mood, tags),
  licence/attribution fields, folder indexing and lexical-semantic search
  with synonym expansion.
- **Quality control** (`app/engines/quality_control.py`): missing media,
  invalid timestamps, overlaps without crossfade, abrupt transitions,
  short/unnatural loops, clipping, true-peak excess, loudness off target,
  dialogue masking, A/V sync and silent mix checks.
- **Premiere-ready export** (`app/exporters/premiere.py`, `report.py`):
  mastered final mix, per-track stems, combined dialogue stem, copied source
  assets, FCP7 XML (xmeml v4) timeline, automation CSVs, ducking settings,
  Markdown/JSON/CSV reports, `export_manifest.json`, optional zip, never
  overwriting an existing package.
- **Headless CLI** (`app/cli.py`): `doctor`, `analyze`, `design`, `approve`,
  `render`, `qc`, `export`, `pipeline`, `library-index`, `library-list`,
  `library-search`, `library-set`, `presets`.
- **PySide6 desktop interface** (`app/ui`, `app/main.py`): dark studio theme,
  left project/library panel, centre video preview + scenes / recommendations
  / report tabs, bottom multitrack timeline (drag, trim, fade curves, mute /
  solo, zoom, context menu) with waveform strip, right clip-properties and
  sound-design/mastering/voice panel, Settings / Export / Import dialogs,
  background task workers, undo/redo, preview rendering with QC.
- **Demo generators** (`scripts/generate_demo_assets.py`,
  `scripts/generate_demo_video.py`): CC0 procedural sound library (14 music
  loops, 25 SFX, 10 ambience loops) and a synthetic 3-scene demo video.
- **Automated tests**: 88 tests across 8 files (unit, integration, CLI
  subprocess end-to-end).
- **Documentation & repository files**: README, LICENSE (MIT), CHANGELOG,
  CONTRIBUTING, `docs/` (architecture, usage, AI providers, Premiere export,
  troubleshooting, roadmap), `.env.example`, `requirements*.txt`,
  `pyproject.toml`, GitHub Actions CI workflow, architecture diagram.

### Fixed

- Processed-dialogue cache is now keyed by the video **content fingerprint**
  instead of path + duration, so replacing or re-encoding a video at the same
  path can no longer reuse stale enhanced audio.
- Director-mode workflow: added the CLI `approve` command (`--all`,
  `--approve IDS`, `--reject IDS`), clip ids in `design` output, a warning on
  `export` when proposed clips would be skipped, and `pipeline --mode
  director` now stops before exporting unapproved recommendations unless
  `--approve-all` is passed.

### Verified

- All 88 automated tests pass (`python -m unittest discover -s tests`).
- End-to-end CLI runs with a freshly generated demo library and synthetic
  video: `pipeline` (youtube_education + zip, cinematic), `render`, `qc`,
  `design --mode director`, `approve --all`, `export`; all 7 design presets
  produce QC `PASS` renders that hit their loudness targets and true-peak
  ceilings.

### Known limitations

- The PySide6 desktop UI has **not yet been run** on a real Qt display in the
  development sandbox (PySide6 was unavailable offline); it is syntax-checked
  and its backend calls are tested, but runtime verification on Windows/macOS
  is still pending.
- Live AI provider calls (vision / LLM / STT) are covered by unit tests with a
  mocked HTTP layer only; real endpoints were not called in CI.
- The exported FCP7 XML is structurally validated but has not been imported
  into Adobe Premiere Pro in an automated test; automation is baked into the
  stems (see `docs/PREMIERE_EXPORT.md`).
- Echo/reverb reduction and speaker diarization are not implemented; library
  search is lexical-semantic (synonyms) rather than embedding-based.
- Heuristic scene/emotion analysis is colour/motion/speech-activity based and
  is intentionally labelled `heuristic`; connect an AI provider for reliable
  people/object/action understanding.
- Long-video memory footprint is not optimised (stems are held in RAM).

[0.1.0]: https://github.com/your-username/AI-AUDIO-DIRECTOR/releases/tag/v0.1.0
