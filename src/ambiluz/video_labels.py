"""Labels for the offline camera workflow."""
from . import i18n

_WORDS = {
 "entry": ("По видео…", "За відео…", "From video…"),
 "title": ("Подбор цвета по видео", "Добір кольору за відео", "Match colors from video"),
 "start": ("Сними экран и свет на стене", "Зніми екран і світло на стіні", "Record the screen and the wall"),
 "prep": (
    "1. Поставь телефон неподвижно. В кадре нужны экран и освещённая стена.\n\n"
    "2. Отключи HDR и фильтры. Зафиксируй экспозицию и баланс белого, если можно. Сними без пересвета.\n\n"
    "3. Начни запись и запусти серию. После отсчёта цвета будут меняться 24 секунды. Esc остановит показ.\n\n"
    "4. Перенеси MP4 или MOV на ПК. Выдели экран и свечение. Выбери оттенки и подстрой их на глаз.",
    "1. Зафіксуй телефон. У кадрі мають бути екран та освітлена стіна.\n\n"
    "2. Вимкни HDR та фільтри. За можливості зафіксуй експозицію й баланс білого. Уникай пересвічення.\n\n"
    "3. Почни запис і запусти серію. Після відліку кольори змінюватимуться 24 секунди. Esc зупинить показ.\n\n"
    "4. Перенеси MP4 або MOV на ПК. Виділи екран та світіння. Вибери відтінки й відкоригуй їх на око.",
    "1. Keep your phone fixed. Frame both the monitor and the light on the wall.\n\n"
    "2. Turn off HDR and filters. Lock exposure and white balance if possible. Avoid clipped highlights.\n\n"
    "3. Start recording and run the sequence. After the countdown, colors cycle for 24 seconds. Esc stops the sequence.\n\n"
    "4. Copy the MP4 or MOV to this PC. Mark the screen and glow, then pick the colors to adjust."),
 "local": ("Видео остаётся на ПК. Prism читает до 90 секунд, без звука. Кадры и путь к файлу не сохраняются.",
           "Відео лишається на ПК. Prism читає до 90 секунд без звуку. Кадри та шлях до файлу не зберігаються.",
           "Video stays on this PC. Prism reads up to 90 seconds without audio. Frames and file paths are discarded."),
 "show": ("Показать серию", "Показати серію", "Run sequence"),
 "open": ("Открыть видео", "Відкрити відео", "Open video"),
 "open2": ("Открыть второй ролик", "Відкрити друге відео", "Open second clip"),
 "back": ("Назад", "Назад", "Back"),
 "cancel": ("Отмена", "Скасувати", "Cancel"),
 "stop": ("Остановить", "Зупинити", "Stop"),
 "again": ("Повторная съёмка", "Повторна зйомка", "Record again"),
 "verify": ("Проверить по видео", "Перевірити за відео", "Verify with video"),
 "second": (
    "Сними ещё один ролик с выбранными поправками. Оставь телефон, свет и настройки камеры как были. Запусти серию заново, затем открой новый файл. В таблице появятся два измерения для каждого цвета.",
    "Зніми ще одне відео з вибраними поправками. Не змінюй положення телефона, освітлення та параметри камери. Запусти серію ще раз і відкрий новий файл. У таблиці буде по два вимірювання кожного кольору.",
    "Record another clip using the selected adjustments. Keep phone, lighting and camera settings unchanged. Run the sequence again and open the new file to compare both measurements for each color."),
 "areas": ("Отметь две области без рамки монитора, бликов и прямого света диодов.",
           "Познач дві ділянки без рамки монітора, відблисків і прямого світла діодів.",
           "Mark two patches. Avoid the bezel, glare and direct LEDs."),
 "analyze": ("Сравнить цвета", "Порівняти кольори", "Compare colors"),
 "live": ("Показывать на ленте", "Показувати на стрічці", "Preview on strip"),
 "hold": ("Зажми для сравнения", "Утримуй для порівняння", "Hold for original"),
 "save": ("Применить выбранные", "Застосувати вибрані", "Apply selection"),
 "draft": ("Выбери цвет. Меньше ошибка — ближе оттенок. Для проверки сними вторую серию.",
           "Вибери колір. Менша похибка означає ближчий відтінок. Для перевірки зніми другу серію.",
           "Pick a color. Lower error means a closer hue. Record a second series to check."),
 "result": ("Два замера. Сними галочку, чтобы вернуть исходный оттенок. Новые правки ещё не измерены.",
            "Два виміри. Зніми позначку, щоб повернути початковий колір. Нові зміни ще не виміряні.",
            "Two measurements. Uncheck a color to undo its change. Further edits are unmeasured."),
 "busy": ("Читаю видео", "Читаю відео", "Reading video"),
 "ready": ("Серия закончилась. Останови запись и открой ролик с телефона.", "Серію завершено. Зупини запис та відкрий відео з телефона.", "Sequence complete. Stop recording and open the clip."),
 "aborted": ("Показ прерван. Проверь подключение и паузу ленты.", "Показ перервано. Перевір підключення та паузу стрічки.", "Stopped. Check the strip connection and pause state."),
 "duplicate": ("Это первая запись. Для сравнения нужен другой ролик.", "Це перший запис. Для порівняння потрібне інше відео.", "Same clip. Record a new one to compare."),
 "short": ("Нужна полная серия 24 с в обычной скорости.", "Потрібна повна серія 24 с зі звичайною швидкістю.", "Use the full 24-second sequence at normal speed."),
 "sequence": ("Не вижу серию Prism. Проверь область экрана и начало записи.", "Не бачу серії Prism. Перевір ділянку екрана та початок запису.", "Sequence not found. Check the screen region and video start."),
 "wall": ("Проверь область стены. Нужен достаточно яркий отражённый свет.", "Перевір ділянку стіни. Потрібне досить яскраве відбите світло.", "Check the wall region. Include enough reflected light."),
 "quality": ("Ненадёжный замер. Закрепи телефон, зафиксируй экспозицию и пересними без пересветов.", "Ненадійний вимір. Зафіксуй телефон та експозицію і перезніми без пересвічення.", "Unreliable measurement. Fix the camera, lock exposure and avoid clipping."),
 "video_file": ("Выбери локальный MP4 или MOV.", "Вибери локальний MP4 або MOV.", "Select a local MP4 or MOV."),
 "video_size": ("Нужен непустой файл до 4 ГиБ.", "Потрібен непорожній файл до 4 ГіБ.", "Use a nonempty file up to 4 GiB."),
 "video_roi": ("Проверь обе области.", "Перевір обидві ділянки.", "Check both regions."),
 "video_ffmpeg": ("Нет FFmpeg. См. README-RU.txt.", "Немає FFmpeg. Див. README-RU.txt.", "FFmpeg not found. See README-RU.txt."),
 "video_decode": ("Не удалось прочитать видео. Попробуй MP4 H.264.", "Не вдалося прочитати відео. Спробуй MP4 H.264.", "Cannot read clip. Try an H.264 MP4."),
 "video_timeout": ("Время вышло. Обрежь лишнее и повтори.", "Час вичерпано. Обріж зайве та повтори.", "Timed out. Trim the clip and retry."),
 "clipped": ("Пропущен пересвет", "Пропущено пересвічення", "Clipped samples skipped"),
 "dim": ("Пропущены тёмные", "Пропущено темні", "Dim samples skipped"),
 "unstable": ("Пропущены нестабильные", "Пропущено нестабільні", "Unstable samples skipped"),
 "exposure": ("Менялась экспозиция", "Змінювалась експозиція", "Exposure drift"),
 "limit": ("Поправка ограничена", "Поправку обмежено", "Adjustment limited"),
 "backup": ("Не удалось сохранить резервную калибровку. Изменения не применены.", "Не вдалося зберегти резервне калібрування. Зміни не застосовано.", "Could not back up the calibration. No changes applied."),
 "start_s": ("Старт, c", "Початок, с", "Start, s"),
 "warning": ("Проверь выбор областей", "Перевір вибір ділянок", "Check regions"),
}

def tr(key):
    return _WORDS.get(key, _WORDS["video_decode"])[{"ru": 0, "uk": 1}.get(i18n.current, 2)]
