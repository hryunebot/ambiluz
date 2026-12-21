"""Capture targets and localized messages. Do not persist HWNDs or window names."""

from . import i18n

CAPTURE_DEFAULTS = {
    "capture_source": "monitor",
    "capture_display": "",          # Windows monitor name, or "" for primary/index
    "capture_rect": [0, 0, 0, 0],   # monitor-relative x, y, width, height in physical pixels
    "capture_aspect": "auto",
}
ASPECTS = {"1:1": (1, 1), "4:3": (4, 3), "16:9": (16, 9),
           "21:9": (21, 9), "32:9": (32, 9)}

LABELS = {
    "en": {
        "title": "Capture source", "source": "Source", "monitor": "Monitor",
        "window": "Window", "region": "Region", "primary": "Primary monitor",
        "refresh": "Refresh", "select": "Select a window", "aspect": "Framing",
        "auto": "Automatic", "native": "No crop", "backend": "Capture method",
        "width": "Width", "height": "Height", "apply": "Apply", "ok": "Source updated",
        "region_hint": "Use physical pixels from the monitor’s top left. The entire region must fit.",
        "window_hint": "Only the visible client area of the active window is captured. Overlays may appear. Select the window again after restart.",
        "auto_hint": "Automatic detects black bars in full-screen video, selected windows and regions.",
        "manual_hint": "The selected ratio crops the source from the center.",
        "missing": "The selected monitor is unavailable. Choose another monitor or reconnect it.",
        "inactive": "Capture paused. Restore the selected window and bring it to the front.",
        "gone": "The window closed or changed. Select it again in settings.",
        "cross": "Keep the entire window on one monitor.",
        "bad": "Invalid selection. Check the region coordinates and dimensions.",
        "current": "Selected window", "coords": "Region in pixels", "manual": "Choose a window first.",
    },
    "ru": {
        "title": "Источник захвата", "source": "Источник", "monitor": "Монитор",
        "window": "Окно", "region": "Область", "primary": "Основной монитор",
        "refresh": "Обновить", "select": "Выберите окно", "aspect": "Кадрирование",
        "auto": "Авто", "native": "Без обрезки", "backend": "Захват",
        "width": "Ширина", "height": "Высота", "apply": "Применить", "ok": "Источник обновлён",
        "region_hint": "Укажите физические пиксели от левого верхнего угла монитора. Вся область должна помещаться на экране.",
        "window_hint": "Захватывается видимая часть активного окна без рамки. Перекрытия могут попасть в кадр. После перезапуска выберите окно снова.",
        "auto_hint": "Автоматический режим распознаёт чёрные полосы в полноэкранном видео, выбранных окнах и областях.",
        "manual_hint": "Программа обрежет изображение от центра до выбранного формата.",
        "missing": "Выбранный монитор недоступен. Подключите его или выберите другой.",
        "inactive": "Захват приостановлен. Разверните выбранное окно и переключитесь на него.",
        "gone": "Окно закрыто или изменилось. Выберите его заново в настройках.",
        "cross": "Переместите окно целиком на один монитор.",
        "bad": "Проверьте координаты и размер области. Она должна помещаться на мониторе.",
        "current": "Выбранное окно", "coords": "Область в пикселях", "manual": "Сначала выберите окно.",
    },
    "uk": {
        "title": "Джерело захоплення", "source": "Джерело", "monitor": "Монітор",
        "window": "Вікно", "region": "Область", "primary": "Основний монітор",
        "refresh": "Оновити", "select": "Виберіть вікно", "aspect": "Кадрування",
        "auto": "Авто", "native": "Без обрізання", "backend": "Захоплення",
        "width": "Ширина", "height": "Висота", "apply": "Застосувати", "ok": "Джерело оновлено",
        "region_hint": "Укажіть фізичні пікселі від лівого верхнього кута монітора. Область має вміщатися на екрані.",
        "window_hint": "Захоплюється видима частина активного вікна без рамки. Накладення можуть потрапити в кадр. Після перезапуску виберіть вікно знову.",
        "auto_hint": "Автоматичний режим розпізнає чорні смуги в повноекранному відео, вибраних вікнах та областях.",
        "manual_hint": "Зображення буде обрізано від центру до вибраного формату.",
        "missing": "Вибраний монітор недоступний. Під’єднайте його або виберіть інший.",
        "inactive": "Захоплення призупинено. Відновіть вибране вікно й перейдіть до нього.",
        "gone": "Вікно закрите або змінилося. Виберіть його знову в налаштуваннях.",
        "cross": "Перемістіть усе вікно на один монітор.",
        "bad": "Перевірте координати та розмір області. Вона має вміщатися на моніторі.",
        "current": "Вибране вікно", "coords": "Область у пікселях", "manual": "Спочатку виберіть вікно.",
    },
}


def label(key):
    return LABELS.get(i18n.current, LABELS["en"])[key]
