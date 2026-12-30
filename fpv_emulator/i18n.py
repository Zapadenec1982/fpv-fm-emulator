"""Minimal i18n layer.

English is the **source language**: English strings are used directly in the code
and act as translation keys. Ukrainian comes from the catalog below.

Usage::

    from .i18n import t, set_language
    set_language("uk")
    print(t("Output"))                     # -> "Вихід"
    print(t("Frame: {n} samples", n=1000))  # formatting via kwargs

Language selection:
  * GUI  — combo box (saved via QSettings), default English
  * CLI  — ``--lang uk|en`` flag
  * both — env var ``FPV_LANG=uk`` as a fallback default
"""
from __future__ import annotations

import os
from typing import Dict, List

DEFAULT_LANGUAGE = "en"
LANGUAGES: Dict[str, str] = {"en": "English", "uk": "Українська"}

_lang = DEFAULT_LANGUAGE

# Ukrainian catalog: English key -> Ukrainian text.
# Keys must match the English strings used in the code exactly.
CATALOG_UK: Dict[str, str] = {
    "Pluto was not checked: the problem is on this computer, not with the board.": "Pluto не перевірено: проблема на цьому компʼютері, а не в платі.",
    "The libiio library is not installed on this computer. The iio module in .venv (pylibiio {ver}) is only the Python side of it and does nothing on its own. {install}": "На цьому компʼютері не встановлено бібліотеку libiio. Модуль iio у .venv (pylibiio {ver}) — лише її Python-обгортка, і сам по собі він нічого не вміє. {install}",
    "libiio is installed ({path}), but pylibiio {ver} cannot use it: {err}. That is usually a libiio of another version — 1.x changed the API — or a 32-bit build under a 64-bit Python. {install}": "libiio встановлено ({path}), але pylibiio {ver} не може з нею працювати: {err}. Зазвичай це libiio іншої версії (у 1.x змінився API) або 32-бітна збірка під 64-бітним Python. {install}",
    "Install libiio {ver} for Windows from Analog Devices — the file ending in setup.exe at {url} — then restart the emulator.": "Встановіть libiio {ver} для Windows від Analog Devices — файл, що закінчується на setup.exe, за адресою {url} — і перезапустіть емулятор.",
    "Install libiio {ver} (Debian/Ubuntu: apt install libiio0; other systems: {url}), then restart the emulator.": "Встановіть libiio {ver} (Debian/Ubuntu: apt install libiio0; інші системи: {url}) і перезапустіть емулятор.",
    "Take that version, not 1.x: pylibiio {ver} was written for libiio 0.x, and 1.x changed the API.": "Беріть саме цю версію, не 1.x: pylibiio {ver} написано під libiio 0.x, а в 1.x змінився API.",
    "pylibiio (the iio module) is not installed. Install it with: pip install pyadi-iio pylibiio": "pylibiio (модуль iio) не встановлено. Встановіть: pip install pyadi-iio pylibiio",
    "nothing answers at {host}": "за адресою {host} ніхто не відповідає",
    "the USB device could not be opened — it is unplugged, or another program is holding it (a second copy of the emulator, IIO Oscilloscope, other SDR software)": "USB-пристрій не вдалося відкрити — його не підключено, або його тримає інша програма (друга копія емулятора, IIO Oscilloscope, інша SDR-програма)",
    "There is a board on USB, though: {found}. Set the URI to usb: to use it — that means the board on USB, whatever address it gets.": "Зате на USB є плата: {found}. Задайте URI usb:, щоб працювати з нею, — так позначається плата на USB, хай яку адресу вона отримає.",
    "Boards on USB: {found}. Set the URI to one of these.": "Плати на USB: {found}. Задайте URI однієї з них.",
    "No Pluto is visible on USB. Check the cable and give the board ~20 s to boot after plugging it in; on Windows the Pluto USB drivers (PlutoSDR-M2k-USB-Drivers from Analog Devices) must be installed.": "На USB не видно жодного Pluto. Перевірте кабель і дайте платі ~20 с завантажитися після підключення; у Windows мають бути встановлені USB-драйвери Pluto (PlutoSDR-M2k-USB-Drivers від Analog Devices).",
    "The address {host} goes through the board's USB network adapter — «PlutoSDR USB Ethernet/RNDIS Gadget» in Device Manager. If it shows an error there, replug the board or try another USB port.": "Адреса {host} працює через мережевий USB-адаптер плати — «PlutoSDR USB Ethernet/RNDIS Gadget» у Диспетчері пристроїв. Якщо там помилка — перепідключіть плату або спробуйте інший USB-порт.",
    "TX range check failed: {err}": "Перевірка меж TX не вдалася: {err}",
    "This .venv was built by a different Python than the one running it — which is what happens when the project folder is copied between computers with .venv inside. It cannot be copied: it records the path of the Python that made it and holds binaries compiled for that exact version. Delete the .venv folder and run setup.bat on this computer (on Linux: .venv-linux and setup.sh).": "Це .venv створено іншим Python, ніж той, що його запускає — так буває, коли папку проєкту копіюють між компʼютерами разом із .venv. Копіювати його не можна: воно памʼятає шлях до Python, який його створив, і містить бінарники, скомпільовані саме під ту версію. Видаліть папку .venv і запустіть setup.bat на цьому компʼютері (у Linux: .venv-linux і setup.sh).",
    "This signal needs a {want} MHz transmit filter; the board allows up to {max} MHz, so {used} MHz was applied. The outermost sidebands are attenuated — the video and the line rate are unchanged.": "Цьому сигналу потрібен передавальний фільтр {want} МГц; плата дозволяє щонайбільше {max} МГц, тож застосовано {used} МГц. Крайні бічні смуги приглушені — саме відео й рядкова частота не змінюються.",
    "This scenario uses {fs} MSPS. The profile the detector recognises needs at least {min} MSPS: below that the colour subcarrier aliases and the occupied bandwidth is too narrow, so the carrier reads as strong and is not recognised as video.": "Цей сценарій використовує {fs} MSPS. Профілю, який розпізнає детектор, потрібно щонайменше {min} MSPS: нижче цього кольорова піднесуча аліасить, а зайнята смуга завузька — несуча читається як сильна, але не розпізнається як відео.",
    "Two drones, the far one stronger (diagnostic)": "Два дрони, дальній сильніший (діагностика)",
    "Two drones at the same level (5.8 GHz)": "Два дрони однакового рівня (5.8 ГГц)",
    "Verbose": "Детально",
    "Repeat the notes about how the board had to be configured on every run. Off, each one is shown once per session — a board that always needs the same accommodation says so once, not every Start. Problems with the signal are never filed away here.": "Повторювати нотатки про те, як довелося налаштувати плату, на кожному запуску. Якщо вимкнено — кожна показується раз за сеанс: плата, якій завжди потрібне те саме, скаже про це один раз, а не на кожному Старті. Проблеми із сигналом сюди не ховаються ніколи.",
    "Failed to start the GUI:": "Не вдалося запустити GUI:",
    "Hint: run setup.bat (on Linux: setup.sh) again or check the dependencies (pip install -r requirements.txt).": "Підказка: запустіть setup.bat (у Linux: setup.sh) ще раз або перевірте залежності (pip install -r requirements.txt).",
    "FPV FM emulator v{version}": "FPV FM-емулятор v{version}",
    "Auto": "Авто",
    "Firmware:": "Прошивка:",
    "Firmware: not reported": "Прошивка: не повідомляється",
    "Firmware: {name} ({version})": "Прошивка: {name} ({version})",
    "Firmware: {version} (not recognised)": "Прошивка: {version} (не розпізнано)",
    "Auto tries the filtered path first and falls back if the board refuses it — right for both boards here. Pick a firmware only to force one route: Tezuka skips the attempt, Analog Devices refuses to fall back.": "«Авто» спершу пробує шлях із фільтром і відкочується, якщо плата його не приймає — це правильний вибір для обох наших плат. Обирайте прошивку лише щоб примусово задати маршрут: «Tezuka» пропускає спробу, «Analog Devices» відмовляється відкочуватись.",
    "The firmware profile is set to {chosen}, but this board reports {actual} ({version}). The profile is being applied as you selected it — set it to {auto} to let the board decide.": "Профіль прошивки задано як {chosen}, але ця плата повідомляє {actual} ({version}). Профіль застосовано так, як ви його обрали — поставте {auto}, щоб рішення приймала сама плата.",
    "The {profile} firmware profile does not set the rate any other way. Switch the profile to {auto} to let the board be asked without the FIR filter.": "Профіль прошивки {profile} не встановлює частоту жодним іншим способом. Перемкніть профіль на {auto}, щоб плату запитали без FIR-фільтра.",
    "The {profile} firmware profile set {rate} MSPS with the FIR filter off, without trying the filtered path first. Image rejection either side of the passband is a little weaker — the video itself is unchanged.": "Профіль прошивки {profile} встановив {rate} MSPS із вимкненим FIR-фільтром, навіть не пробуючи спершу шлях із фільтром. Придушення дзеркал обабіч смуги трохи гірше — саме відео не змінюється.",
    "Setting the sample rate to {rate} MSPS with the FIR filter off did not take (firmware profile: {profile}).{avail}": "Встановити частоту дискретизації {rate} MSPS із вимкненим FIR-фільтром не вдалося (профіль прошивки: {profile}).{avail}",
    "[info] firmware profile forced to «{name}» — it stays set for the next launch too. Auto is right for both boards.": "[info] профіль прошивки примусово встановлено на «{name}» — він лишиться таким і на наступний запуск. Для обох наших плат правильний вибір — «Авто».",
    "[info] firmware profile: {name} (not auto)": "[info] профіль прошивки: {name} (не «Авто»)",
    "firmware profile: which ways of setting the sample rate may be tried (default: auto — try the filtered path, fall back)": "профіль прошивки: які способи задання частоти дискретизації дозволено пробувати (типово: auto — спробувати шлях із фільтром, за потреби відкотитись)",
    "This board does not accept {wanted} MSPS — it allows {min}–{max}. Set the sample rate within that range (in the GUI: 'Sample rate'). It is not adjusted for you: the video timing is generated for the rate you asked for, so substituting another one here would transmit a picture the detector no longer recognises.": "Ця плата не приймає {wanted} MSPS — вона дозволяє {min}–{max}. Задайте частоту дискретизації в цих межах (у GUI: «Частота дискретизації»). Автоматично її не змінюємо: відеотайминг згенеровано саме під запитану частоту, тож підміна тут вивела б у ефір картинку, яку детектор уже не розпізнає.",
    "This board refused the interpolating FIR filter that comes with the sample rate; {rate} MSPS was set with the filter off. Image rejection either side of the passband is a little weaker — the video itself is unchanged.": "Ця плата не прийняла інтерполяційний FIR-фільтр, який іде разом із частотою дискретизації; {rate} MSPS встановлено з вимкненим фільтром. Придушення дзеркал обабіч смуги трохи гірше — саме відео не змінюється.",
    "The device rejected {attr} = {value}{unit} ({err}).{avail}": "Пристрій відхилив {attr} = {value}{unit} ({err}).{avail}",
    "It accepts: {range}": "Він приймає: {range}",
    "IIO devices: {list}": "IIO-пристрої: {list}",
    "  control: {name}": "  керування: {name}",
    "  RX DMA:  {name}": "  RX DMA:    {name}",
    "  TX DMA:  {name}": "  TX DMA:    {name}",
    "  -> this image has no transmit path; the emulator cannot use it (an RX-only FPGA image such as maia-hdl does this). A stock Pluto image is required.": "  -> у цьому образі немає тракту передачі; емулятор не зможе його використати (так поводяться приймальні FPGA-образи, як-от maia-hdl). Потрібен стоковий образ Pluto.",
    "  -> non-standard names; the emulator adapts to them.": "  -> нестандартні імена; емулятор до них пристосується.",
    "This device has no transmit path — the emulator cannot use it. {details}": "Цей пристрій не має тракту передачі — емулятор не може його використати. {details}",
    "per-carrier power, dB, comma separated, matching --freq-list (overrides --gain)": "потужність на кожну несучу, дБ, через кому, у порядку --freq-list (має пріоритет над --gain)",
    "power, dB — -30 measured optimal for the 1.2 GHz band": "потужність, дБ — для діапазону 1.2 ГГц виміряно оптимальні -30",
    "cycle across several carriers, MHz, comma separated (overrides --freq-mhz)": "перебирати кілька несучих, МГц, через кому (має пріоритет над --freq-mhz)",
    "random extra pause, 0..N s — must cover one sweep period": "випадкова додаткова пауза, 0..N с — має перекривати період свіпу",
    "line meaning the detector dropped the target; the next trial waits for it instead of guessing with a fixed pause": "рядок, що означає «детектор відпустив ціль»; наступний замір чекає на нього замість фіксованої паузи",
    "single carrier, MHz (ignored when --freq-list is given)": "одна несуча, МГц (ігнорується, якщо задано --freq-list)",
    "tx() succeeded but the TX buffer is not playing (attempt {n})": "tx() пройшов, але TX-буфер не програється (спроба {n})",
    "The transmitter did not start after {n} attempts — the device is busy or in a stale state. Close anything else using the Pluto (the GUI, another run); if nothing is, unplug the USB, wait ~10 s and plug it back in. ({err})": "Передавач не запустився після {n} спроб — пристрій зайнятий або в підвислому стані. Закрийте все інше, що використовує Pluto (GUI, інший прогін); якщо нічого немає — вийміть USB, зачекайте ~10 с і встроміть назад. ({err})",
    "Port {port} is busy — another program is holding it (a 'listen' session or a serial terminal). Close it and retry.": "Порт {port} зайнятий — його тримає інша програма (сеанс 'listen' або термінал). Закрийте її й повторіть.",
    "Cannot open port {port}: {err}": "Не вдалося відкрити порт {port}: {err}",
    "regular expression marking video acquisition; capture the frequency as (?P<mhz>...) to reject other channels": "регулярний вираз, що позначає захоплення відео; частоту ловіть як (?P<mhz>...), щоб відкидати чужі канали",
    "second marker: confirmed detection (empty = only the first)": "друга мітка: підтверджене виявлення (порожньо = лише перша)",
    "how far the reported frequency may differ from ours": "наскільки заявлена частота може відрізнятися від нашої",
    "VIDEO ACQUIRED": "ВІДЕО ЗАХОПЛЕНО",
    "DETECTION CONFIRMED": "ВИЯВЛЕННЯ ПІДТВЕРДЖЕНО",
    "Note: a sweeping detector adds where-in-the-sweep it was, so the spread reflects the sweep period rather than measurement noise.": "Зауваження: детектор сканує, тож розкид відображає період свіпу, а не похибку вимірювання.",
    "pyserial is not installed. Install it with: pip install pyserial": "pyserial не встановлено. Встановіть: pip install pyserial",
    "No serial ports found (or pyserial is not installed).": "Послідовних портів не знайдено (або pyserial не встановлено).",
    "Serial ports:": "Послідовні порти:",
    "Listening on {port} at {baud} baud — Ctrl+C to stop.": "Слухаю {port} на {baud} бод — Ctrl+C щоб зупинити.",
    "Buffer: {n} samples = {mb} MB | {trials} trials @ {mhz} MHz": "Буфер: {n} семплів = {mb} МБ | {trials} замірів @ {mhz} МГц",
    "command -> RF": "команда -> РЧ",
    "  buffer upload": "  заливання буфера",
    "  after DMA armed": "  після озброєння DMA",
    "Written: {path}": "Записано: {path}",
    "Detector log: {port}@{baud} | pattern: {pattern}": "Лог детектора: {port}@{baud} | шаблон: {pattern}",
    "{trials} trials @ {mhz} MHz, gain {gain} dB, gap {gap} s": "{trials} замірів @ {mhz} МГц, підсилення {gain} дБ, пауза {gap} с",
    "List serial ports": "Список послідовних портів",
    "Print the detector log with arrival timestamps": "Друкувати лог детектора з мітками часу надходження",
    "COM port, e.g. COM5": "COM-порт, напр. COM5",
    "write the trials to this CSV": "записати заміри в цей CSV",
    "Measure command -> RF using the Pluto's own receiver": "Виміряти команда -> РЧ власним приймачем Pluto",
    "use a frequency where TX->RX leakage is strong": "частота, де витік TX->RX сильний",
    "Measure how long the detector takes to report the signal": "Виміряти, за скільки детектор повідомляє про сигнал",
    "COM port of the detector, e.g. COM5": "COM-порт детектора, напр. COM5",
    "silence between trials — long enough for the detector to release": "тиша між замірами — достатня, щоб детектор відпустив ціль",
    "subtract our own command -> RF delay (see bench-tx)": "відняти нашу власну затримку команда -> РЧ (див. bench-tx)",
    "no successful measurements": "успішних вимірів немає",
    "missed": "промахів",
    "Pluto is reachable at {uri}, but opening it failed: {err}": "Pluto доступний за {uri}, але відкрити його не вдалося: {err}",
    "Details (send this when reporting the problem):": "Подробиці (надішліть це, якщо повідомляєте про проблему):",
    "Aliasing risk: pattern '{pattern}' reaches a peak excursion of {peak} MHz, above 0.45*fs = {limit} MHz. Increase sample_rate or reduce the deviation/offsets.": "Ризик аліасингу: патерн '{pattern}' дає пікову екскурсію {peak} МГц, це вище за 0.45*fs = {limit} МГц. Підніміть sample_rate або зменшіть девіацію/зсуви.",
    "Block 'signal:' must be a mapping": "Блок 'signal:' має бути словником",
    "Block '{stype}:' must be a non-empty mapping": "Блок '{stype}:' має бути непорожнім словником",
    "Carrier:     {mhz} MHz  ({ch})": "Несуча:      {mhz} МГц  ({ch})",
    "Channel name '{name}' is ambiguous — use a qualified name: {list}": "Ім'я каналу '{name}' неоднозначне — вкажіть його разом із бендом: {list}",
    "Color patterns always transmit the burst and the chroma subcarrier — this switch only affects black-and-white patterns.": "Кольорові патерни завжди передають burst і піднесучу хроми — цей перемикач діє лише на чорно-білі патерни.",
    "Details were written to:": "Подробиці записано у:",
    "FPV emulator — startup error": "FPV-емулятор — помилка запуску",
    "Failed to deactivate the TX stream ({err}) — the device may still be radiating": "Не вдалося зупинити TX-потік ({err}) — пристрій може досі випромінювати",
    "the buffer is still playing": "буфер досі грає",
    "The board keeps its transmit oscillator (TX LO) switched off, so nothing goes on air. On Tezuka firmware set tx_power_save = no in config.txt on the board's USB drive; builds older than v0.3.14159 have no such option and need an update.": "Плата тримає гетеродин передавача (TX LO) вимкненим, тож в ефірі нічого немає. На прошивці Tezuka поставте tx_power_save = no у config.txt на USB-диску плати; у збірках, старіших за v0.3.14159, такої опції немає — їх треба оновити.",
    "The board's transmit oscillator (TX LO) was switched off; it is on for this transmission and goes off again on Stop.": "Гетеродин передавача (TX LO) на платі був вимкнений; на час передачі його ввімкнено, після «Стоп» він знову вимкнеться.",
    "Failed to stop the Pluto TX buffer ({err}) — the device may still be radiating": "Не вдалося зупинити TX-буфер Pluto ({err}) — пристрій може досі випромінювати",
    "Field 'ranges' must be a list of start_mhz/stop_mhz/step_mhz items": "Поле 'ranges' має бути списком елементів start_mhz/stop_mhz/step_mhz",
    "Field 'stop_mhz' ({stop}) must not be below 'start_mhz' ({start})": "Поле 'stop_mhz' ({stop}) не може бути меншим за 'start_mhz' ({start})",
    "Field '{field}' is required in 'ranges'": "Поле '{field}' обов'язкове в 'ranges'",
    "Field '{field}' must be a number, got '{value}'": "Поле '{field}' має бути числом, отримано '{value}'",
    "Field '{field}' must be 0 or greater, got {value}": "Поле '{field}' має бути 0 або більше, отримано {value}",
    "Field '{field}' must be greater than 0, got {value}": "Поле '{field}' має бути більше за 0, отримано {value}",
    "Field '{field}' must be within {min}..{max} dB (0 = maximum power), got {value}": "Поле '{field}' має бути в межах {min}..{max} дБ (0 = максимум потужності), отримано {value}",
    "Field '{field}' must not be empty": "Поле '{field}' не може бути порожнім",
    "Not available while transmitting — press Stop first.": "Недоступно під час передачі — спершу натисніть «Стоп».",
    "Scenario «{name}» — values below come from the scenario file.": "Сценарій «{name}» — значення нижче взяті з файлу сценарію.",
    "Signal:      {std} · {pattern} · deviation {dev} MHz pp": "Сигнал:      {std} · {pattern} · девіація {dev} МГц pp",
    "SoapySDR writeStream failed {n} times in a row (code {code}) — transmission stopped": "SoapySDR writeStream дав збій {n} разів поспіль (код {code}) — передачу зупинено",
    "Stopping the transmission — the window will close once the device is released…": "Зупиняю передачу — вікно закриється, щойно пристрій буде звільнено…",
    "The 'sweep' block resolves to zero frequencies — check channels / band / group / freq_list_mhz / ranges.": "Блок 'sweep' не дає жодної частоти — перевірте channels / band / group / freq_list_mhz / ranges.",
    "The previous transmission thread is still running — TX was not restarted (device {device} is busy)": "Попередній потік передачі ще працює — TX не перезапущено (пристрій {device} зайнятий)",
    "The scenario file sets the carrier. Choose «Manual carrier (static)» to send on a channel of your own; a digital link is chosen there under «Link».": "Несучу задає файл сценарію. Щоб передавати на своєму каналі, оберіть «Ручна несуча (static)»; цифровий лінк вибирається там, у полі «Лінк».",
    "The scenario file sets the standard, pattern, sample rate and deviation. Choose «Manual carrier (static)» to set them by hand.": "Стандарт, патерн, частоту дискретизації й девіацію задає файл сценарію. Щоб виставити їх вручну, оберіть «Ручна несуча (static)».",
    "The transmission thread did not stop within {sec} s — the device may still be radiating": "Потік передачі не зупинився за {sec} с — пристрій може досі випромінювати",
    "Transmission failed: {err}": "Передача обірвалась: {err}",
    "[ERROR] transmission failed: {message}": "[ПОМИЛКА] передача обірвалась: {message}",
    "[RANGE] {start}–{stop} MHz, step {step} MHz -> {n} point(s), actually {first}–{last} MHz": "[ДІАПАЗОН] {start}–{stop} МГц, крок {step} МГц -> {n} точ., фактично {first}–{last} МГц",
    "[WARN] The device was not released in time — closing anyway.": "[УВАГА] Пристрій не звільнився вчасно — закриваю попри це.",
    "[WARN] gain {value} dB is outside {min}..{max} dB — clamped to {clamped} dB.": "[УВАГА] підсилення {value} дБ поза межами {min}..{max} дБ — обмежено до {clamped} дБ.",
    "[WARN] {msg}": "[УВАГА] {msg}",
    "⚠ Occupied bandwidth is wider than the sample rate — raise fs or lower the deviation.": "⚠ Зайнята смуга ширша за частоту дискретизації — підніміть fs або зменшіть девіацію.",
    "Drones {a} MHz and {b} MHz are only {gap} MHz apart — below {min_gap} MHz the carriers merge into one blob for the detector.": "Дрони {a} МГц і {b} МГц рознесені лише на {gap} МГц — нижче за {min_gap} МГц несучі зливаються для детектора в одну пляму.",
    "Two drones at once (5.8 GHz)": "Два дрони одночасно (5.8 ГГц)",
    "Probe an ADALM-Pluto / Pluto+": "Проба ADALM-Pluto / Pluto+",
    "  deviation pp={dev} MHz, occupied bandwidth ~{bw} MHz": "  девіація pp={dev} МГц, зайнята смуга ~{bw} МГц",
    "  standard={std}, pattern={pattern}, fs={fs} MSPS": "  стандарт={std}, патерн={pattern}, fs={fs} MSPS",
    "  {name}  {freq} MHz   (band {band})": "  {name}  {freq} МГц   (банд {band})",
    " (lap {lap})": " (коло {lap})",
    ", bw ~{bw} MHz": ", смуга ~{bw} МГц",
    ", gain {gain} dB": ", підсил. {gain} дБ",
    "1.2/1.3 GHz (representative set)": "1.2/1.3 ГГц (репрезентативний набір)",
    "2.4 GHz analog (representative set)": "2.4 ГГц аналогові (репрезентативний набір)",
    "3.3 GHz (representative set)": "3.3 ГГц (репрезентативний набір)",
    "900 MHz (representative set)": "900 МГц (репрезентативний набір)",
    "Aliasing risk: peak excursion {peak} MHz exceeds 0.45*fs = {limit} MHz. Increase sample_rate or reduce the deviation/offsets.": "Ризик аліасингу: пікова екскурсія {peak} МГц перевищує 0.45*fs = {limit} МГц. Підніміть sample_rate або зменшіть девіацію/зсуви.",
    "An AD9361 mod or an external up-converter is required.": "Потрібен AD9361-мод або зовнішній ап-конвертер.",
    "Analog FPV video (FM) emulator on Pluto+ for testing FPV detectors": "Емулятор аналогового FPV-відео (ЧМ) на Pluto+ для перевірки детекторів FPV",
    "Available scenarios:": "Доступні сценарії:",
    "Backend:": "Backend:",
    "Backend: {backend}  |  fs={fs} MSPS  |  scenario: {name}": "Backend: {backend}  |  fs={fs} MSPS  |  сценарій: {name}",
    "Band A / Boscam A (5.8 GHz)": "Band A / Boscam A (5.8 ГГц)",
    "Band B / Boscam B (5.8 GHz)": "Band B / Boscam B (5.8 ГГц)",
    "Band E / Boscam E (5.8 GHz)": "Band E / Boscam E (5.8 ГГц)",
    "Band F / Airwave / FatShark (5.8 GHz)": "Band F / Airwave / FatShark (5.8 ГГц)",
    "Band L / low race (5.8 GHz, vendor variant)": "Band L / low race (5.8 ГГц, варіант виробника)",
    "Band:": "Банд:",
    "Carrier:": "Несуча:",
    "Carrier:     {mhz} MHz": "Несуча:      {mhz} МГц",
    "Channel:": "Канал:",
    "Check the settings / up-converter.": "Перевірте налаштування/ап-конвертер.",
    "Color burst": "Кольоровий burst",
    "Color patterns:  {items}   (requires fs >= ~13 MSPS)": "Кольорові патерни:  {items}   (потрібна fs >= ~13 MSPS)",
    "Deviation:": "Девіація:",
    "PAL50 and NTSC60 are simplified progressive signals. PAL625 and NTSC525 are interlaced, with the exact timing of the broadcast standards; their buffer is 8 and 4 times longer.": "PAL50 і NTSC60 — спрощені прогресивні сигнали. PAL625 і NTSC525 — черезрядкові, з точними таймінгами мовних стандартів; їхній буфер у 8 і 4 рази довший.",
    "File output": "Запис у файл",
    "Length:": "Тривалість:",
    "one frame": "один кадр",
    "Noise, CNR:": "Шум, CNR:",
    "Carrier offset:": "Зсув несучої:",
    "Carrier drift:": "Дрейф несучої:",
    "s": "с",
    "dB": "дБ",
    "kHz": "кГц",
    "kHz/s": "кГц/с",
    "Carrier-to-noise ratio in 17 MHz, the width of this FM video. The reference bandwidth and the noise seed can be changed in a scenario or on the command line.": "Відношення несуча/шум у смузі 17 МГц — це ширина такого ЧМ-відео. Опорну смугу й зерно шуму можна змінити у сценарії або в командному рядку.",
    "Noise: CNR {cnr} dB in {bw} MHz (C/N0 {cn0} dB·Hz, {full} dB across the whole {fs} MSPS)": "Шум: CNR {cnr} дБ у {bw} МГц (C/N0 {cn0} дБ·Гц, {full} дБ в усій смузі {fs} MSPS)",
    "Carrier offset: {cfo} kHz, drift {drift} kHz/s": "Зсув несучої: {cfo} кГц, дрейф {drift} кГц/с",
    "File length: {s} s, ~{mb} MB": "Тривалість файлу: {s} с, ~{mb} МБ",
    "File option '{field}': {value} is not a usable value": "Опція файлу '{field}': значення {value} непридатне",
    "Unknown file option '{field}'. Available: {list}": "Невідома опція файлу '{field}'. Є: {list}",
    "Block 'file:' must be a mapping": "Блок 'file:' має бути набором «ключ: значення»",
    "Stopped before the file was complete — nothing was written to {path}": "Зупинено до завершення файлу — у {path} нічого не записано",
    "Noise, carrier offset and length apply to backend=file only — backend={kind} gets the clean signal.": "Шум, зсув несучої й тривалість діють лише для backend=file — backend={kind} отримує чистий сигнал.",
    "{flags}: only for --backend file (and the gen command)": "{flags}: лише для --backend file (і команди gen)",
    "file output (gen, tx --backend file)": "запис у файл (gen, tx --backend file)",
    "length of the file, s (default: one frame)": "тривалість файлу, с (типово: один кадр)",
    "add white noise: carrier-to-noise ratio, dB (default: no noise)": "додати білий шум: відношення несуча/шум, дБ (типово: без шуму)",
    "bandwidth the CNR refers to (default {bw})": "смуга, до якої віднесено CNR (типово {bw})",
    "carrier offset, Hz": "зсув несучої, Гц",
    "carrier drift, Hz per second": "дрейф несучої, Гц за секунду",
    "noise seed (default 1): the same seed repeats the same noise": "зерно шуму (типово 1): те саме зерно дає той самий шум",
    "AC coupling:": "AC-звʼязок:",
    "off": "вимкнено",
    "Field '{field}' must be true or false, got '{value}'": "Поле '{field}' має бути true або false, отримано '{value}'",
    "The sound subcarrier (sound_mhz) must be 6.0, 6.5 or both, got {value}": "Звукова піднесуча (sound_mhz) має бути 6.0, 6.5 або обидві, отримано {value}",
    "A sound subcarrier of {mhz} MHz needs a sample rate above {min} MSPS": "Звукова піднесуча {mhz} МГц потребує частоти дискретизації понад {min} MSPS",
    "Inverted video: the sync tip is the highest frequency": "Інвертоване відео: вершина синхри — найвища частота",
    "Pre-emphasis: CCIR 405": "Передспотворення: CCIR 405",
    "Sound subcarrier: {mhz} MHz, {level} dBc": "Звукова піднесуча: {mhz} МГц, {level} dBc",
    "inverted video: the sync tip is the highest frequency instead of the lowest": "інвертоване відео: вершина синхри — найвища частота замість найнижчої",
    "video pre-emphasis by CCIR 405 (ITU-R F.405-1)": "передспотворення відео за CCIR 405 (ITU-R F.405-1)",
    "FM sound subcarrier with a 1 kHz tone: 6.0, 6.5 or both as 6.0,6.5; 0 = off (default)": "ЧМ-піднесуча звуку з тоном 1 кГц: 6.0, 6.5 або обидві як 6.0,6.5; 0 = вимкнено (типово)",
    "Sound:": "Звук:",
    "Showing an image or a video needs ffmpeg, and it is not on the PATH. Install it (Windows: winget install ffmpeg; Linux: apt install ffmpeg; macOS: brew install ffmpeg).": "Щоб показати зображення або відео, потрібен ffmpeg, а в PATH його немає. Встановіть його (Windows: winget install ffmpeg; Linux: apt install ffmpeg; macOS: brew install ffmpeg).",
    "No such image or video file: {path}": "Немає такого файлу зображення чи відео: {path}",
    "ffmpeg found no picture in {path}: {reason}": "ffmpeg не знайшов картинки в {path}: {reason}",
    "no reason given": "причину не названо",
    "Field '{field}' must be a file name, got '{value}'": "Поле '{field}' має бути іменем файлу, отримано '{value}'",
    "multi_drone shows patterns only, not an image or a video": "multi_drone показує лише патерни, не зображення чи відео",
    "[MEDIA] {file}: rendering…": "[МЕДІА] {file}: готую сигнал…",
    "[MEDIA] {file}: still image": "[МЕДІА] {file}: нерухоме зображення",
    "[MEDIA] {file}: video, made while the file is written": "[МЕДІА] {file}: відео, створюється під час запису файлу",
    "[MEDIA] {file}: {s} s of video in the buffer, repeated": "[МЕДІА] {file}: у буфері {s} с відео, повторюються",
    "image or video file to show instead of the pattern (needs ffmpeg)": "файл зображення або відео, який показати замість патерна (потрібен ffmpeg)",
    "Image/video:": "Фото/відео:",
    "none — the pattern is shown": "немає — іде патерн",
    "An image or a video file shown instead of the pattern (needs ffmpeg). A Pluto repeats the first fraction of a second of a video, a HackRF or SoapySDR device several seconds, a file holds as much as its length says.": "Файл зображення або відео, який показати замість патерна (потрібен ffmpeg). Pluto повторює першу частку секунди відео, HackRF або пристрій SoapySDR — кілька секунд, у файл потрапляє стільки, скільки задано тривалістю.",
    "Choose an image or a video file": "Вибрати файл зображення або відео",
    "Picture:     {file}": "Картинка:    {file}",
    "FM sound subcarrier with a 1 kHz tone, at the level the RTC6705 transmitter chip gives it. It widens the signal to about 20 MHz.": "ЧМ-піднесуча звуку з тоном 1 кГц, з рівнем, який дає мікросхема передавача RTC6705. Розширює сигнал приблизно до 20 МГц.",
    "Inverted video": "Інвертоване відео",
    "The sync tip becomes the highest frequency instead of the lowest.": "Вершина синхри стає найвищою частотою замість найнижчої.",
    "CCIR 405 pre-emphasis": "Передспотворення CCIR 405",
    "Detail gains about 3 dB and large areas lose 10 to 11 dB of deviation. The receiver has to undo it.": "Дрібні деталі отримують приблизно +3 дБ девіації, а великі ділянки втрачають 10–11 дБ. Приймач має це скасувати.",
    "ms": "мс",
    "A real transmitter is AC coupled: after the vertical sync the baseline shifts and creeps back with this time constant. 0 = off. About 13 ms fits the one real transmitter measured. Smaller is a harsher test: at 0.3 ms the shift is as high as the sync pulse itself.": "Справжній передавач має звʼязок по змінному струму: після кадрової синхри базова лінія зсувається й повертається з цією сталою часу. 0 = вимкнено. Близько 13 мс відповідає єдиному виміряному реальному передавачу. Менше значення — жорсткіша перевірка: за 0.3 мс зсув сягає висоти самого синхроімпульсу.",
    "AC coupling: {tau} ms": "AC-звʼязок: {tau} мс",
    "AC-coupled transmitter: time constant of the baseline drift after the vertical sync, ms; 0 = off (default). About 13 fits the one real transmitter measured": "передавач зі звʼязком по змінному струму: стала часу, з якою базова лінія повертається після кадрової синхри, мс; 0 = вимкнено (типово). Близько 13 відповідає єдиному виміряному реальному передавачу",
    "The AC coupling time constant must be 0 (off) or a positive number of milliseconds, got {value}": "Стала часу AC-звʼязку має бути 0 (вимкнено) або додатним числом мілісекунд, отримано {value}",
    "must be 0 or greater, got {value}": "має бути 0 або більше, отримано {value}",
    "Direct 5.8 GHz: {answer}": "5.8 ГГц напряму: {answer}",
    "Do not retune TX during the probe": "Не перестроювати TX під час проби",
    "Drone list is empty": "Список дронів порожній",
    "Event log:": "Журнал подій:",
    "FPV FM emulator for Pluto+ and HackRF · test signal for FPV detectors": "FPV FM-емулятор для Pluto+ і HackRF · тестовий сигнал для детекторів FPV",
    "Field 'type' must be one of {types}, got '{value}'": "Поле 'type' має бути одним з {types}, отримано '{value}'",
    "File (file):": "Файл (file):",
    "Find Pluto and determine its frequency range": "Знайти Pluto й визначити діапазон",
    "Frame:       {n} samples · {ms} ms": "Кадр:        {n} семпл · {ms} мс",
    "Frame:       {n} samples · {ms} ms · buffer ~{mb} MB": "Кадр:        {n} семпл · {ms} мс · буфер ~{mb} МБ",
    "Frequency": "Частота",
    "Frequency {freq} MHz is outside the {chip} range ({min}–{max} MHz).": "Частота {freq} МГц поза діапазоном {chip} ({min}–{max} МГц).",
    "Generate IQ into a file (no hardware)": "Згенерувати IQ у файл (без апаратури)",
    "HW range:": "HW-діапазон:",
    "Language:": "Мова:",
    "Likely type: {preset}": "Ймовірний тип: {preset}",
    "Line rate:   {khz} kHz": "Рядкова:     {khz} кГц",
    "List SDRs": "Список SDR",
    "List SDRs via SoapySDR": "Список SDR через SoapySDR",
    "List bands/channels": "Список діапазонів/каналів",
    "List scenarios": "Список сценаріїв",
    "List test patterns": "Список тестових патернів",
    "Luma patterns (B/W): {items}": "Люма-патерни (ч/б): {items}",
    "MHz": "МГц",
    "MHz pp": "МГц pp",
    "Manual carrier (static)": "Ручна несуча (static)",
    "Missing block '{stype}:' for a scenario of type '{stype}'": "Відсутній блок '{stype}:' для сценарію типу '{stype}'",
    "Mode": "Режим",
    "NO (a mod / up-converter is required)": "НІ (потрібен мод/ап-конвертер)",
    "No HW preset '{preset}'. Available: {list}": "Немає HW-пресету '{preset}'. Є: {list}",
    "No SoapySDR devices found (or SoapySDR is not installed).": "SoapySDR-пристроїв не знайдено (або SoapySDR не встановлено).",
    "No scenarios found in config/scenarios": "Сценаріїв не знайдено у config/scenarios",
    "Occupied bandwidth ~{bw} MHz (fs={fs} MSPS){alias}": "Зайнята смуга ~{bw} МГц (fs={fs} MSPS){alias}",
    "Output": "Вихід",
    "Pattern:": "Патерн:",
    "Pluto URI (backend=pluto)": "URI Pluto (backend=pluto)",
    "Pluto connected: {uri}": "Pluto підключено: {uri}",
    "Pluto not found ({uri}): {err}": "Pluto не знайдено ({uri}): {err}",
    "Power (tx_hardwaregain)": "Потужність (tx_hardwaregain)",
    "Power ramp R4 (drone approaching / moving away)": "Рамп потужності R4 (наближення/віддалення дрона)",
    "Probe Pluto": "Проба Pluto",
    "Probe finished": "Проба завершена",
    "Probing Pluto…": "Проба Pluto…",
    "Raceband (5.8 GHz)": "Raceband (5.8 ГГц)",
    "Raceband sweep (5.8 GHz)": "Свіп по Raceband (5.8 ГГц)",
    "SDR (soapy):": "SDR (soapy):",
    "SDRs found (SoapySDR):": "Знайдені SDR (SoapySDR):",
    "Sample rate {fs} MSPS is too low for color {std}: the {sc} MHz subcarrier will alias. Increase fs to >= {min_fs} MSPS.": "Замала fs {fs} MSPS для кольору {std}: піднесуча {sc} МГц завернеться. Підніміть fs до >= {min_fs} MSPS.",
    "Sample rate {fs} MSPS is too low for {std}: {n} samples per line. Increase fs.": "Замала частота дискретизації {fs} MSPS для {std}: {n} семплів на рядок. Підніміть fs.",
    "Sample rate {fs} MSPS is too low: {n} samples/line.": "Замала fs {fs} MSPS: {n} семплів/рядок.",
    "Sample rate:": "Част. дискр.:",
    "Scenario not found: {path}": "Сценарій не знайдено: {path}",
    "Scenario: {name}": "Сценарій: {name}",
    "Signal": "Сигнал",
    "SoapySDR device args (backend=soapy): driver=hackrf|lime|uhd|bladerf": "аргументи пристрою SoapySDR (backend=soapy): driver=hackrf|lime|uhd|bladerf",
    "SoapySDR is not installed. Install SoapySDR + the device driver: Windows — PothosSDR (contains SoapySDR and the drivers); Linux — apt install python3-soapysdr soapysdr-module-hackrf (or -lime/-uhd/-bladerf).": "SoapySDR не встановлено. Постав SoapySDR + драйвер пристрою: Windows — PothosSDR (містить SoapySDR і драйвери); Linux — apt install python3-soapysdr soapysdr-module-hackrf (або -lime/-uhd/-bladerf).",
    "Specify '{key}' or 'freq_mhz'": "Задайте '{key}' або 'freq_mhz'",
    "Specify --channel, --freq-mhz or --scenario": "Задайте --channel, --freq-mhz або --scenario",
    "Standard {std} has no color subcarrier": "Стандарт {std} не має кольорової піднесучої",
    "Standard:": "Стандарт:",
    "Static carrier R1": "Статична несуча R1",
    "Stopped": "Зупинено",
    "Stopping…": "Зупинка…",
    "Sweep across bands (detector coverage check)": "Свіп по діапазонах (перевірка покриття детектора)",
    "Sweep across ranges (example)": "Свіп по діапазонах (приклад)",
    "TX LO: {min} – {max} MHz": "TX LO: {min} – {max} МГц",
    "Too few samples for the active part of the line ({n}).": "Замало семплів на активну частину рядка ({n}).",
    "Too few samples for the active part of the line ({n}). Increase fs.": "Замало семплів на активну частину рядка ({n}). Підніміть fs.",
    "Transmit (Pluto/HackRF/file/null) or run a scenario": "Передавати (Pluto/HackRF/file/null) або запустити сценарій",
    "URI Pluto:": "URI Pluto:",
    "Unknown backend '{kind}' (pluto|hackrf|soapy|file|null)": "Невідомий backend '{kind}' (pluto|hackrf|soapy|file|null)",
    "Unknown band '{band}'": "Невідомий банд '{band}'",
    "Unknown channel '{name}'. Available: {list}": "Невідомий канал '{name}'. Доступні: {list}",
    "Unknown color pattern '{pattern}'. Available: {list}": "Невідомий кольоровий патерн '{pattern}'. Доступні: {list}",
    "Unknown pattern '{pattern}'": "Невідомий патерн '{pattern}'",
    "Unknown pattern '{pattern}'. Available: {list}": "Невідомий патерн '{pattern}'. Доступні: {list}",
    "Unknown scenario type '{stype}'": "Невідомий тип сценарію '{stype}'",
    "Unknown standard '{name}'. Available: {list}": "Невідомий стандарт '{name}'. Доступні: {list}",
    "Windows: install PothosSDR. Linux: apt install python3-soapysdr soapysdr-module-<driver>.": "Windows: постав PothosSDR. Linux: apt install python3-soapysdr soapysdr-module-<драйвер>.",
    "Wrote {n} samples ({ms} ms/frame) -> {out}": "Записано {n} семплів ({ms} мс/кадр) -> {out}",
    "YES": "ТАК",
    "[ERROR] {msg}": "[ПОМИЛКА] {msg}",
    "[GAIN] power -> {gain} dB (applied)": "[GAIN] потужність -> {gain} дБ (застосовано)",
    "[MULTI] center {center} MHz, {n_drones} drone(s), offsets {offsets} MHz, span ~{span} MHz": "[MULTI] центр {center} МГц, {n_drones} дрон(ів), зсуви {offsets} МГц, розмах ~{span} МГц",
    "[PAUSE] silence {seconds} s (RF off) @ {freq} MHz": "[PAUSE] тиша {seconds} с (RF off) @ {freq} МГц",
    "[PWR ] {channel} @ {freq} MHz, gain {gain} dB": "[PWR ] {channel} @ {freq} МГц, підсил. {gain} дБ",
    "[START] scenario '{name}' (type {type})": "[START] сценарій '{name}' (тип {type})",
    "[STOP ] scenario '{name}'": "[STOP ] сценарій '{name}'",
    "[TUNE] {channel} @ {freq} MHz": "[TUNE] {channel} @ {freq} МГц",
    "[WARN] backend = null — dry run, nothing goes on air.": "[УВАГА] backend = null — сухий прогін, у ефір нічого не йде.",
    "[info] Color pattern — fs raised to 20 MSPS (subcarrier + wide bandwidth).": "[info] Кольоровий патерн — fs піднято до 20 MSPS (піднесуча + широка смуга).",
    "[info] backend = soapy — set the device in the «SDR (soapy)» field (e.g. driver=hackrf|lime|uhd). «List SDRs» shows what is available.": "[info] backend = soapy — задай пристрій у полі «SDR (soapy)» (напр. driver=hackrf|lime|uhd). «Список SDR» покаже доступні.",
    "e.g. R1": "напр. R1",
    "file for backend=file": "файл для backend=file",
    "hold for N seconds (static)": "тримати N секунд (static)",
    "interface language (default: from the FPV_LANG env var, else en)": "мова інтерфейсу (типово: зі змінної оточення FPV_LANG, інакше en)",
    "manual carrier, MHz": "несуча вручну, МГц",
    "multi_drone: specify the 'drones' list": "multi_drone: задайте список 'drones'",
    "no context": "немає контексту",
    "pp deviation, Hz": "девіація pp, Гц",
    "pyadi-iio is not installed — skipping the TX range check": "pyadi-iio не встановлено — пропускаю перевірку меж TX",
    "pyadi-iio is not installed. Install it with: pip install pyadi-iio pylibiio": "pyadi-iio не встановлено. Встановіть: pip install pyadi-iio pylibiio",
    "scenario file or name from config/scenarios": "файл або ім'я сценарію з config/scenarios",
    "sweep: specify channels | band | group | freq_list_mhz": "sweep: задайте channels | band | group | freq_list_mhz",
    "tx_hardwaregain, dB (0=max)": "tx_hardwaregain, дБ (0=макс)",
    "{ch} @ {mhz} MHz, {gain} dB": "{ch} @ {mhz} МГц, {gain} дБ",
    "{v} dB": "{v} дБ",
    "— all —": "— всі —",
    "— start: {name} —": "— старт: {name} —",
    "■ Stop": "■ Стоп",
    "▶ Start": "▶ Старт",
    "⚠ ALIASING (raise fs)": "⚠ АЛІАСИНГ (підніміть fs)",
    "libhackrf was not found. Windows: run «python scripts/fetch_hackrf.py» (it puts the library into third_party/hackrf) or install PothosSDR / radioconda. Linux: apt install libhackrf0. Or set HACKRF_LIB to the full path of the library.": "libhackrf не знайдено. Windows: запустіть «python scripts/fetch_hackrf.py» (він покладе бібліотеку в third_party/hackrf) або встановіть PothosSDR / radioconda. Linux: apt install libhackrf0. Або задайте у змінній HACKRF_LIB повний шлях до бібліотеки.",
    "HackRF could not be opened ({err}). It is unplugged, held by another program, or stuck in transmit after a run that was killed — press RESET on the board (or replug it) and try again.": "Не вдалося відкрити HackRF ({err}). Його не підключено, його тримає інша програма, або він завис у режимі передачі після примусово перерваного запуску — натисніть RESET на платі (або перепідключіть її) і спробуйте ще раз.",
    "HackRF not found: {err}": "HackRF не знайдено: {err}",
    "HackRF connected": "HackRF підключено",
    "  TX: {fmin}–{fmax} MHz, {smin}–{smax} MSPS, 8-bit IQ": "  TX: {fmin}–{fmax} МГц, {smin}–{smax} MSPS, IQ 8 біт",
    "  Direct 5.8 GHz: YES (output power there is low)": "  5.8 ГГц напряму: ТАК (вихідна потужність там низька)",
    "HackRF does not accept {wanted} MSPS — it allows {min}–{max}. Set the sample rate within that range (in the GUI: 'Sample rate').": "HackRF не приймає {wanted} MSPS — він дозволяє {min}–{max}. Задайте частоту дискретизації в цих межах (у GUI: «Частота дискретизації»).",
    "This signal needs a {want} MHz transmit filter; the HackRF allows up to {max} MHz, so {used} MHz was applied. The outermost sidebands are attenuated — the video and the line rate are unchanged.": "Цьому сигналу потрібен передавальний фільтр {want} МГц; HackRF дозволяє щонайбільше {max} МГц, тож застосовано {used} МГц. Крайні бічні смуги приглушені — саме відео й рядкова частота не змінюються.",
    "HackRF stopped streaming (USB error or unplugged) — nothing is on air.": "HackRF припинив потік (помилка USB або його відʼєднано) — в ефірі нічого немає.",
    "Failed to stop the HackRF transmission ({err}) — the device may still be radiating": "Не вдалося зупинити передачу HackRF ({err}) — пристрій, можливо, досі випромінює",
    "empty = the first HackRF found": "порожньо = перший знайдений HackRF",
    "RF amplifier +14 dB": "RF-підсилювач +14 дБ",
    "Lets the power slider reach 14 dB further: without it 0 dB is TXVGA 47 dB, with it 0 dB is TXVGA 47 dB + the amplifier. The amplifier is switched on only when the slider asks for more than TXVGA alone gives. Never run it without an antenna or a load on the output.": "Дає повзунку потужності ще 14 дБ: без нього 0 дБ — це TXVGA 47 дБ, з ним 0 дБ — це TXVGA 47 дБ + підсилювач. Підсилювач вмикається лише тоді, коли повзунок просить більше, ніж дає сам TXVGA. Ніколи не вмикайте його без антени чи навантаження на виході.",
    "HackRF serial:": "Серійник HackRF:",
    "HackRF:": "HackRF:",
    "Probe HackRF": "Проба HackRF",
    "Probing HackRF…": "Проба HackRF…",
    "[info] backend = hackrf — 2–20 MSPS, power 0..-47 dB (0..-61 dB with the RF amplifier), carrier up to 7250 MHz (above 6000 unofficially; on this bench the detector saw it up to 7250 MHz at maximum power). «Probe HackRF» checks the board.": "[info] backend = hackrf — 2–20 MSPS, потужність 0..-47 дБ (0..-61 дБ з RF-підсилювачем), несуча до 7250 МГц (вище 6000 — неофіційно; на цьому стенді детектор бачив її до 7250 МГц на максимальній потужності). «Проба HackRF» перевіряє плату.",
    "which board to probe (default: pluto)": "яку плату перевіряти (типово: pluto)",
    "HackRF serial (backend=hackrf); default: the first one found": "серійник HackRF (backend=hackrf); типово — перший знайдений",
    "HackRF: allow the +14 dB RF amplifier (power reaches 0..-61 dB)": "HackRF: дозволити RF-підсилювач +14 дБ (потужність сягає 0..-61 дБ)",
    "This Python cannot read zstd. Use Python 3.14+ or run: pip install zstandard": "Цей Python не вміє читати zstd. Використайте Python 3.14+ або виконайте: pip install zstandard",
    "Fetch libhackrf for Windows into third_party/hackrf": "Завантажити libhackrf для Windows у third_party/hackrf",
    "Downloading {url}": "Завантаження {url}",
    "[ERROR] {name}: sha256 {got} does not match the pinned {want} — this package was not extracted.": "[ПОМИЛКА] {name}: sha256 {got} не збігається із закріпленим {want} — цей пакет не розпаковано.",
    "Done. Check the board with: python -m fpv_emulator.cli probe --device hackrf": "Готово. Перевірте плату: python -m fpv_emulator.cli probe --device hackrf",
    "[info] HackRF: sample rate lowered to {max} MSPS — its maximum.": "[info] HackRF: частоту дискретизації знижено до {max} MSPS — це його максимум.",
    "Power (TXVGA + RF amplifier)": "Потужність (TXVGA + RF-підсилювач)",
    "Power (TXVGA)": "Потужність (TXVGA)",
    "  Unofficially tunes up to {max} MHz, with little or no output power above the rating": "  Неофіційно перестроюється до {max} МГц, але вище номіналу потужності майже або зовсім немає",
    "Frequency {freq} MHz is above the {chip} rating ({max} MHz). It tunes up to {tune} MHz unofficially, with far less output power. On this bench the detector still saw it at 6500, 7000 and 7250 MHz with the power at maximum (0 dB, RF amplifier on) — keep it there up here.": "Частота {freq} МГц вище номіналу {chip} ({max} МГц). Неофіційно він перестроюється до {tune} МГц, але потужність там значно менша. На цьому стенді детектор усе ж бачив його на 6500, 7000 і 7250 МГц на максимальній потужності (0 дБ, RF-підсилювач увімкнено) — тут тримайте її на максимумі.",
    "HackRF at {freq} MHz is above its rated {rated} MHz: it tunes there unofficially and puts out little or no power. A detector that does not see this carrier says nothing about the detector.": "HackRF на {freq} МГц — вище свого номіналу {rated} МГц: туди він перестроюється неофіційно і видає мало або зовсім не видає потужності. Якщо детектор не бачить цієї несучої, це нічого не каже про детектор.",
    "HackRF cannot be tuned to {freq} MHz — it tunes {min}–{max} MHz (above {rated} MHz unofficially).": "HackRF не можна перестроїти на {freq} МГц — він перестроюється в межах {min}–{max} МГц (вище {rated} МГц — неофіційно).",
    "[info] carrier lowered to {max} MHz — the top of this backend's range.": "[info] несучу знижено до {max} МГц — це верхня межа цього бекенду.",
    "The board has no room for a buffer of {mib} MiB (Cannot allocate memory). Make «Pluto buffer» smaller: 16 MiB is the default, a LibreSDR on Tezuka took up to 63.": "Плата не має місця для буфера {mib} МіБ (Cannot allocate memory). Зменште «Буфер Pluto»: за замовчуванням 16 МіБ, LibreSDR на Tezuka брала до 63.",
    "must be a whole number from {lo} to {hi}, got {value}": "має бути ціле число від {lo} до {hi}, отримано {value}",
    "memory of the Pluto that holds a video, MiB (backend=pluto). It repeats what fits: 16 MiB is 0.2 s at 20 MSPS. Default 16; a board without room for more says so at Start": "памʼять Pluto, у якій лежить відео, МіБ (backend=pluto). Плата повторює те, що влізло: 16 МіБ — це 0,2 с при 20 MSPS. За замовчуванням 16; плата, якій бракує місця, скаже це на старті",
    "MiB": "МіБ",
    "Memory of the Pluto that holds a video; the board repeats what fits: 16 MiB is 0.2 s at 20 MSPS. Images and test patterns need little of it. A board without room for more says so at Start — a LibreSDR on Tezuka took up to 63 MiB.": "Памʼять Pluto, у якій лежить відео; плата повторює те, що влізло: 16 МіБ — це 0,2 с при 20 MSPS. Зображенням і тестовим таблицям її треба мало. Плата, якій бракує місця, скаже це на старті — LibreSDR на Tezuka брала до 63 МіБ.",
    "Pluto buffer:": "Буфер Pluto:",
    # digital link (digital.py)
    "Static DJI-like link 5780 MHz": "Статичний лінк як у DJI, 5780 МГц",
    "Analog FM video": "Аналогове FM-відео",
    "DJI-like OFDM, 15 kHz (O3)": "OFDM як у DJI, 15 кГц (O3)",
    "DJI-like OFDM, 30 kHz (O4)": "OFDM як у DJI, 30 кГц (O4)",
    "Unknown link '{link}'. Available: {list}": "Невідомий лінк '{link}'. Доступні: {list}",
    "{link} comes {widths} MHz wide, not {width}":
        "{link} буває шириною {widths} МГц, а не {width}",
    "{link} {width} MHz does not fit in {fs} MSPS: it needs at least {need} MSPS. Raise the "
    "sample rate or take a narrower width.":
        "{link} {width} МГц не вміщається в {fs} MSPS: потрібно щонайменше {need} MSPS. "
        "Підніміть частоту дискретизації або візьміть меншу ширину.",
    "{link} needs a sample rate that holds its {ms} ms frame in whole samples; {fs} MSPS "
    "does not.":
        "{link} потребує частоти дискретизації, за якої його кадр {ms} мс має ціле число "
        "відліків; {fs} MSPS такою не є.",
    "Link: {label}, {width} MHz, {sc} subcarriers {sp} kHz apart, on the air {duty} % of "
    "the time":
        "Лінк: {label}, {width} МГц, {sc} піднесних через {sp} кГц, в ефірі {duty} % часу",
    "A digital link carries no picture: leave out the image or video file":
        "Цифровий лінк не несе картинки: приберіть файл зображення чи відео",
    "multi_drone sends FM video only, not a digital link":
        "multi_drone передає лише FM-відео, не цифровий лінк",
    "[LINK ] {label}, {width} MHz: {s} s in the buffer, repeated":
        "[ЛІНК] {label}, {width} МГц: {s} с у буфері, повторюється",
    "Wrote {n} samples ({s} s) -> {out}": "Записано {n} відліків ({s} с) -> {out}",
    "[WARN] with the carrier offset the link reaches {mhz} MHz from the centre, beyond "
    "fs/2: its edge folds over.":
        "[УВАГА] зі зсувом несучої лінк сягає {mhz} МГц від центру, далі за fs/2: його край "
        "загортається.",
    "[WARN] the link is {width} MHz wide, the TX filter of the AD9361 stops at {limit} MHz: "
    "its edges go out weaker.":
        "[УВАГА] лінк шириною {width} МГц, а TX-фільтр AD9361 закінчується на {limit} МГц: "
        "краї вийдуть слабшими.",
    "The link is {width} MHz wide, the TX filter of the AD9361 stops at {limit} MHz: its "
    "edges go out weaker.":
        "Лінк шириною {width} МГц, а TX-фільтр AD9361 закінчується на {limit} МГц: краї "
        "вийдуть слабшими.",
    "what is sent: fm = analog FM video (default); dji15, dji30 = OFDM with random data "
    "that looks like a DJI link (O3: 15 kHz, O4: 30 kHz) to a scanner, no picture in it":
        "що передавати: fm = аналогове FM-відео (типово); dji15, dji30 = OFDM із "
        "випадковими даними, який для сканера схожий на лінк DJI (O3: 15 кГц, O4: 30 кГц), "
        "без картинки",
    "width of the digital link: dji15 9.5, 18 or 36; dji30 10.9, 18, 36.4 or 46 (default: "
    "the narrowest). It has to fit in 0.9 of the sample rate":
        "ширина цифрового лінку: dji15 9.5, 18 або 36; dji30 10.9, 18, 36.4 або 46 "
        "(типово найменша). Має вміщатися в 0,9 частоти дискретизації",
    "Link:": "Лінк:",
    "Link width:": "Ширина лінку:",
    "Analog FM video, or OFDM with random data that has the physical marks of a DJI link: "
    "subcarrier spacing, symbol period, width, the share of time on the air and the symbol "
    "that repeats. No picture in it, and no real controller or receiver would take it. "
    "What was measured and what is assumed: README.":
        "Аналогове FM-відео або OFDM із випадковими даними, що має фізичні ознаки лінку "
        "DJI: крок піднесних, період символу, ширину, частку часу в ефірі й символ, що "
        "повторюється. Картинки в ньому немає, і справжній пульт чи приймач його не "
        "прийме. Що виміряно, а що припущено: README.",
    "Width of the digital link. It has to fit in 0.9 of the sample rate.":
        "Ширина цифрового лінку. Має вміщатися в 0,9 частоти дискретизації.",
    "Link:        {label}, {width} MHz, on the air {duty} % of the time":
        "Лінк:        {label}, {width} МГц, в ефірі {duty} % часу",
    "Symbol:      {us} µs, {sp} kHz apart; one repeats every {ms} ms":
        "Символ:      {us} мкс, крок {sp} кГц; один повторюється кожні {ms} мс",
    "⚠ Wider than the TX filter of the AD9361 ({limit} MHz): the edges go out weaker.":
        "⚠ Ширше за TX-фільтр AD9361 ({limit} МГц): краї вийдуть слабшими.",
}


def set_language(lang: str) -> None:
    """Set the active language ('en' or 'uk'). Unknown values fall back to English."""
    global _lang
    _lang = lang if lang in LANGUAGES else DEFAULT_LANGUAGE


def get_language() -> str:
    return _lang


def available_languages() -> List[str]:
    return list(LANGUAGES)


def detect_language() -> str:
    """Language from the FPV_LANG env var, else English."""
    env = (os.environ.get("FPV_LANG") or "").strip().lower()
    return env if env in LANGUAGES else DEFAULT_LANGUAGE


def t(text: str, **kwargs) -> str:
    """Translate ``text`` into the active language and format it with ``kwargs``."""
    out = CATALOG_UK.get(text, text) if _lang == "uk" else text
    if kwargs:
        try:
            out = out.format(**kwargs)
        except (KeyError, IndexError, ValueError):
            pass  # never let a bad placeholder break the UI
    return out
