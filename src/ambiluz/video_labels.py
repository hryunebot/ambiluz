"""Labels for the offline camera workflow."""
from . import i18n

_WORDS = {
 "entry": ("Калибровка по видео…", "Калібрування за відео…", "Video calibration…"),
 "title": ("Калибровка по видео", "Калібрування за відео", "Video calibration"),
 "step_record": ("Снять", "Зняти", "Record"),
 "step_mark": ("Выделить", "Виділити", "Mark areas"),
 "step_compare": ("Сравнить", "Порівняти", "Compare"),
 "start": ("В кадре нужны экран и свечение ленты на стене",
           "У кадрі мають бути екран і світло стрічки на стіні",
           "Frame the screen and the strip’s glow on the wall"),
 "record": ("Снять на телефон", "Зняти на телефон", "Record on your phone"),
 "existing": ("Уже есть видео", "Відео вже є", "Already recorded"),
 "prep": (
    "Закрепи телефон. Отключи HDR и фильтры. По возможности зафиксируй экспозицию и баланс белого. Избегай пересвета.\n\n"
    "Сначала начни запись на телефоне. Затем запусти показ цветов.",
    "Зафіксуй телефон. Вимкни HDR та фільтри. За можливості зафіксуй експозицію й баланс білого. Уникай пересвічення.\n\n"
    "Спершу почни запис на телефоні. Потім запусти показ кольорів.",
    "Keep the phone still. Turn off HDR and filters. Lock exposure and white balance if possible. Avoid clipped highlights.\n\n"
    "Start recording on the phone first. Then press the button below to show the colors."),
 "file_help": (
    "Перенеси файл с телефона на этот ПК. В записи нужны все 24 секунды показа Prism без ускорения и замедления.\n\n"
    "После открытия выдели экран и свет на стене.",
    "Перенеси файл із телефона на цей ПК. Потрібні всі 24 секунди показу Prism без прискорення чи сповільнення.\n\n"
    "Після відкриття виділи екран і світло на стіні.",
    "Copy the recording from your phone to this PC. It must include the full 24-second Prism sequence at normal speed.\n\n"
    "Open the file to mark the screen and the wall glow."),
 "record_hint": ("Отсчёт 3 с   ·   Esc остановит показ", "Відлік 3 с   ·   Esc зупинить показ", "3 s countdown   ·   Esc to stop"),
 "file_hint": ("MP4 или MOV   ·   до 4 ГиБ", "MP4 або MOV   ·   до 4 ГіБ", "MP4 or MOV   ·   up to 4 GiB"),
 "local": ("На этом ПК обрабатываются первые 90 с без звука. Кадры и путь к файлу не сохраняются.",
           "На цьому ПК обробляються перші 90 с без звуку. Кадри й шлях до файлу не зберігаються.",
           "Only the first 90 seconds are read locally, without audio. Frames and file paths are discarded."),
 "show": ("Показать цвета · 24 с", "Показати кольори · 24 с", "Show colors · 24 s"),
 "open": ("Открыть видео…", "Відкрити відео…", "Open video…"),
 "open2": ("Открыть второе видео…", "Відкрити друге відео…", "Open second video…"),
 "replace": ("Другой файл…", "Інший файл…", "Change file…"),
 "back": ("Назад", "Назад", "Back"),
 "cancel": ("Отмена", "Скасувати", "Cancel"),
 "stop": ("Остановить", "Зупинити", "Stop"),
 "again": ("Проверь выбранные поправки второй съёмкой",
           "Перевір вибрані поправки другою зйомкою",
           "Check your adjustments with a second recording"),
 "record_again": ("Снять ещё раз", "Зняти ще раз", "Record again"),
 "existing_again": ("Есть второе видео", "Є друге відео", "Have a second clip?"),
 "verify": ("Второй замер…", "Другий вимір…", "Second take…"),
 "verify_again": ("Повторить замер…", "Повторити вимір…", "Measure again…"),
 "second": (
    "Оставь телефон на месте. Сохрани прежнее освещение и настройки камеры.\n\n"
    "Начни новую запись и запусти показ. Prism покажет цвета с выбранными поправками.",
    "Залиш телефон на місці. Збережи те саме освітлення й налаштування камери.\n\n"
    "Почни новий запис і запусти показ. Prism покаже кольори з вибраними поправками.",
    "Keep the phone, lighting and camera settings unchanged.\n\n"
    "Start a new recording, then run the sequence with the selected adjustments."),
 "second_file": (
    "Открой новую запись с поправками. Снова выдели те же участки экрана и стены.\n\n"
    "В таблице появятся два замера. Чем меньше ошибка, тем ближе оттенок.",
    "Відкрий новий запис із поправками. Виділи ті самі ділянки екрана й стіни.\n\n"
    "Таблиця покаже два виміри. Що менша похибка, то ближчий відтінок.",
    "Open the new recording with the adjustments. Mark the same areas on the screen and wall.\n\n"
    "The table will show both readings. Lower error means a closer color."),
 "areas": ("Выдели участок экрана, затем ровно освещённую стену",
           "Виділи ділянку екрана, потім рівномірно освітлену стіну",
           "Mark part of the screen, then an evenly lit patch of wall"),
 "areas2": ("Повтори выделение на тех же участках экрана и стены",
            "Повтори виділення на тих самих ділянках екрана й стіни",
            "Mark the same areas of the screen and wall as before"),
 "analyze": ("Сравнить цвета", "Порівняти кольори", "Compare colors"),
 "live": ("На ленте", "На стрічці", "On strip"),
 "hold": ("Удерживай для сравнения", "Утримуй для порівняння", "Hold for original"),
 "save": ("Применить", "Застосувати", "Apply"),
 "draft": ("Отметь цвета для коррекции. Второй замер покажет, что изменилось.",
           "Познач кольори для корекції. Другий вимір покаже зміни.",
           "Select colors to adjust. A second recording lets you measure the change."),
 "result": ("Сравни два замера. Правки после второй съёмки ещё не измерены.",
            "Порівняй два виміри. Правки після другої зйомки ще не виміряні.",
            "Compare both readings. Edits made after the second recording have not been measured."),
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
 "start_s": ("Старт, с", "Початок, с", "Start, s"),
 "warning": ("Проверь выбор областей", "Перевір вибір ділянок", "Check regions"),
}

def tr(key):
    return _WORDS.get(key, _WORDS["video_decode"])[{"ru": 0, "uk": 1}.get(i18n.current, 2)]
