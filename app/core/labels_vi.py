"""Nhãn tiếng Việt cho các nội dung hiển thị cho người dùng (cảnh, báo cáo, UI).

Mã nội bộ (environment/emotion/mood/track/status...) vẫn giữ tiếng Anh để ổn định
dữ liệu và test; module này chỉ ánh xạ sang tiếng Việt khi hiển thị.
"""

from __future__ import annotations

ENV_VI = {
    "forest": "rừng", "beach": "bãi biển", "city": "thành phố", "office": "văn phòng",
    "restaurant": "nhà hàng", "factory": "nhà máy", "rain": "mưa", "night": "ban đêm",
    "indoor": "trong nhà", "outdoor": "ngoài trời", "nature": "thiên nhiên",
    "wind": "gió", "unknown": "chưa rõ",
}

EMOTION_VI = {
    "happy": "vui vẻ", "sad": "buồn", "exciting": "hào hứng", "suspenseful": "hồi hộp",
    "dramatic": "kịch tính", "funny": "hài hước", "inspirational": "truyền cảm hứng",
    "calm": "bình yên", "tense": "căng thẳng", "neutral": "trung tính",
}

MOOD_VI = {
    "cinematic": "điện ảnh", "emotional": "giàu cảm xúc", "corporate": "doanh nghiệp",
    "documentary": "tài liệu", "energetic": "năng động", "dramatic": "kịch tính",
    "suspense": "hồi hộp", "minimal": "tối giản", "inspirational": "truyền cảm hứng",
    "comedy": "hài hước", "uplifting": "tươi sáng", "calm": "bình yên", "happy": "vui vẻ",
}

TRACK_VI = {
    "A1": "A1 · Giọng gốc",
    "A2": "A2 · Giọng đã xử lý",
    "A3": "A3 · Nhạc nền",
    "A4": "A4 · Hiệu ứng âm thanh",
    "A5": "A5 · Âm thanh môi trường",
    "A6": "A6 · Lớp điện ảnh",
}

STATUS_VI = {"approved": "đã duyệt", "proposed": "chờ duyệt", "rejected": "bị loại"}

ROLE_VI = {
    "dialogue": "giọng gốc", "dialogue_processed": "giọng đã xử lý", "music": "nhạc nền",
    "sfx": "hiệu ứng", "ambient": "âm thanh môi trường", "cinematic": "lớp điện ảnh",
}

SEVERITY_VI = {"error": "lỗi", "warning": "cảnh báo", "info": "thông tin"}

MOMENT_TYPE_VI = {
    "opening": "mở đầu", "ending": "kết thúc", "statement": "câu nói quan trọng",
    "transition": "chuyển cảnh", "reveal": "hé lộ", "peak": "cao trào",
    "moment": "khoảnh khắc", "silence": "im lặng",
}

QC_STATUS_VI = {"PASS": "ĐẠT", "PASS WITH WARNINGS": "ĐẠT (có cảnh báo)", "FAIL": "KHÔNG ĐẠT"}


def env_vi(value) -> str:
    key = str(value or "unknown").strip().lower()
    return ENV_VI.get(key, str(value) if value else "chưa rõ")


def emotion_vi(value) -> str:
    key = str(value or "neutral").strip().lower()
    return EMOTION_VI.get(key, str(value) if value else "trung tính")


def mood_vi(value) -> str:
    key = str(value or "").strip().lower()
    return MOOD_VI.get(key, str(value) if value else "")


def track_vi(track_id: str) -> str:
    return TRACK_VI.get(str(track_id), str(track_id))


def status_vi(value) -> str:
    return STATUS_VI.get(str(value), str(value))


def role_vi(value) -> str:
    return ROLE_VI.get(str(value), str(value or ""))


def severity_vi(value) -> str:
    return SEVERITY_VI.get(str(value), str(value))


def moment_type_vi(value) -> str:
    return MOMENT_TYPE_VI.get(str(value), str(value))


def qc_status_vi(value) -> str:
    return QC_STATUS_VI.get(str(value), str(value))
