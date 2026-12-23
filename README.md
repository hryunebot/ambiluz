<div align="center">

<img src="src/ambiluz/icon.svg" width="110" alt="Логотип Ambiluz">

# Ambiluz Prism

**Українська** · [English](README.en.md)

**Підсвітка в стилі Ambilight для стрічок Skydimo на моніторі у Windows, налаштована під SKA134.**

[![Ліцензія: GPL v3](https://img.shields.io/badge/license-GPL--3.0-blue.svg)](LICENSE)
![Windows](https://img.shields.io/badge/Windows-10%20%7C%2011%20x64-0078d4?logo=windows&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.12-3776ab?logo=python&logoColor=white)

</div>

> **Це форк** проєкту [SrNoelll/skydimo-windows](https://github.com/SrNoelll/skydimo-windows) (Ambiluz 1.0.0, автор Noel Alarcón),
> ліцензія GPL-3.0-or-later. Форк не пов’язаний ні з автором оригіналу, ні зі Skydimo. Що змінено: [CHANGES.md](CHANGES.md) (англійською).
> Попередня версія форку, 1.0.0+hryu, збережена під тегом [`v1.0.0-hryu4`](https://github.com/hryunebot/ambiluz/tree/v1.0.0-hryu4).

## Завантажити

- **Портативна збірка (Windows x64, Python уже всередині):** [Ambiluz-Prism-2.0.2.zip](https://github.com/hryunebot/ambiluz/raw/releases/Ambiluz-Prism-2.0.2.zip)
  (42 МБ, гілка `releases`; SHA-256 `c435d4824d4f863dcb61ff9fcafeaece884f0b5e71d465a6b890915398798fc4`).
  Розпакуйте папку туди, де дозволено запис, і запустіть `Start.cmd`. Встановлення й права адміністратора не потрібні, в автозапуск програма не додається.
  `Demo.cmd` відкриває інтерфейс зі штучною картинкою та імітацією стрічки: екран і COM-порт не використовуються.
- **Цей репозиторій** містить вихідний код: ті самі файли, що й у портативній збірці, але без `runtime\`.
- Є також [сторінка завантаження](https://reddit-tagger.reddit-tagger-server.workers.dev/ambiluz/).

Спершу закрийте офіційну програму Skydimo: COM-порт стрічки може займати лише одна програма.

**Мова програми** береться з Windows, її можна змінити в налаштуваннях. Є українська, російська, англійська, іспанська, французька,
японська та китайська.

Повна інструкція користувача (російською): [README-RU.txt](README-RU.txt). Нотатки для розробників (російською): [SOURCE-RU.txt](SOURCE-RU.txt).
Вимірювання: [bench/README.md](bench/README.md).

## Що є у 2.0.2

- **«Авто» → «Сайти…»** вибирає зону кольору «Аніме» або «Краї» за доменом у видимому адресному рядку активного вікна Opera
  (через Windows UI Automation) та за локальними правилами (до 100 власних). Для невідомих доменів діють «Краї». Адреси, заголовки
  й історія не зберігаються і не потрапляють у журнали, запитів у мережу немає.
- **«Аніме»** враховує й глибшу частину кадру, але найбільшу вагу має край картинки. Тому нерухомі рамки та субтитри не забарвлюють усю сцену.
- **«Колір за відео…»** порівнює екран і стіну на відео з телефона та пропонує поправки для окремих відтінків (потрібен локальний FFmpeg).
- Майстер налаштування, чотири профілі екрана («Стабільно», «Кіно», «Ігри», «Вручну»), імпорт та експорт калібрування, діагностика
  наживо й кнопка «Блимнуло!» у треї: вона зберігає кольори зон і надіслані байти за останні п’ять секунд, щоб потім відтворити їх без стрічки.

Ще не перевірено з новою версією: робота з живою Opera та з фізичною стрічкою.

## Запуск із вихідного коду

```powershell
python -m pip install -r requirements.txt
cd src
python -B -X utf8 -m ambiluz            # програма
python -B -X utf8 -m ambiluz --self-check
python -B -X utf8 -m pytest -W error -q -p no:cacheprovider tests
```

Потрібні Windows x64 і CPython 3.12. Портативне середовище збирає `packaging/build_runtime.py`.

## Ліцензія

GPL-3.0-or-later, див. [LICENSE](LICENSE). Назви моделей згадано лише для опису сумісності.
