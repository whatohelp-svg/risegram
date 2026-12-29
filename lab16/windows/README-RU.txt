FlyGram 16.0 для Windows 10 и 11 x64

Распакуйте ZIP и запустите FlyGram.exe. Установка не требуется. Это тестовая
сборка без цифровой подписи. Сверить контрольную сумму можно через PowerShell
командой Get-FileHash .\FlyGram.exe. Ожидаемое значение находится в SHA256SUMS.

Приложение открывает FlyGram Web в отдельном окне через Microsoft Edge WebView2.
Если в Windows отсутствует WebView2 Runtime, его можно получить у Microsoft
https://developer.microsoft.com/microsoft-edge/webview2/

Клиенту нужен локальный сервер FlyGram 16. Рабочая база FlyGram 15 к нему
не подключена. Запустите Docker Desktop с WSL 2. В терминале Ubuntu в WSL
выполните команды

git clone --branch codex/flygram-16-lab --single-branch --depth 1 https://github.com/whatohelp-svg/risegram.git
cd risegram/lab16
./verify.sh

При первой сборке потребуются интернет, Python 3.10+, Git и место для Docker.
Когда сервер ответит на http://127.0.0.1:18086/, нажмите «Подключиться».
Используйте тестовый номер и LAB_CODE из локального файла .env. Не публикуйте
порты и не передавайте этот файл. Завершение работы сервера с сохранением данных
в том же терминале выполняется командой docker compose stop.

Профиль окна хранится в %LOCALAPPDATA%\FlyGram\Lab16\Profile.
Код и инструкция сборки
https://github.com/whatohelp-svg/risegram/tree/codex/flygram-16-lab/lab16/windows
