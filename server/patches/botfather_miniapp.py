"""Let bot owners register their main Web App via the existing BotFather picker."""
from pathlib import Path

path = Path("internal/app/bots/botfather.go")
src = path.read_text()


def replace(old, new, count=1):
    global src
    if src.count(old) != count:
        raise RuntimeError("Unexpected BotFather source: " + old)
    src = src.replace(old, new)


replace('/setcommands - change the list of commands',
        '/setcommands - change the list of commands\n/newapp - подключить мини-приложение\n/setmenubutton - изменить ссылку и текст кнопки')
replace('if cmd, ok := parseBotCommand(text); ok {', '''if cmd, ok := parseBotCommand(text); ok {
        if cmd == "setmenubutton" || cmd == "setmainapp" { cmd = "newapp" }''')
replace('botFatherCmdNewBot: true, "mybots": true,', 'botFatherCmdNewBot: true, "mybots": true, "newapp": true,')
replace('var pickerPrompts = map[string]string{', '''var pickerPrompts = map[string]string{
    "newapp": "Выберите своего бота или отправьте его @имя. Подойдёт и активное дополнительное имя.",''')
replace('botFatherCmdSetCommands, botFatherCmdSetInline, botFatherCmdSetInlineGeo,',
        '"newapp", botFatherCmdSetCommands, botFatherCmdSetInline, botFatherCmdSetInlineGeo,', 2)
replace('case botFatherCmdSetCommands:\n\t\treturn "OK.', '''case "newapp":
        return fmt.Sprintf("Мини-приложение для @%s\\n\\nПришлите HTTPS-ссылку на первой строке. На второй можно указать текст кнопки. По умолчанию — «Открыть».\\n\\nhttps://example.com/app\\nОткрыть маркет\\n\\nСсылка станет публичной. Не присылайте токен бота. Отмена — /cancel.", username)
    case botFatherCmdSetCommands:
        return "OK.''')
replace('if chosen == nil {\n\t\treturn botReply{Text: "I don', '''if chosen == nil && state.Command == "newapp" {
        alias, found, err := s.users.ByUsername(ctx, username)
        if err != nil { return internalReply() }
        if found && alias.Bot {
            for i := range profiles {
                if profiles[i].user.ID == alias.ID {
                    chosen = &profiles[i].user
                    break
                }
            }
        }
        if chosen == nil {
            return botReply{Text:"Выберите своего бота из списка. Отмена — /cancel."}
        }
    }
    if chosen == nil {
        return botReply{Text: "I don''')
replace('case botFatherCmdSetCommands:\n\t\treply, err = s.applySetCommands', '''case "newapp":
        button, valid := flyMenuButton(text)
        if !valid {
            return botReply{Text:"Нужна одна публичная HTTPS-ссылка без пробелов. На второй строке можно указать короткое название кнопки. Попробуйте ещё раз или отправьте /cancel."}
        }
        if _, err = s.SetBotMenuButton(ctx, botID, button); err != nil {
            return botReply{Text:"Не удалось сохранить мини-приложение. Проверьте ссылку и повторите попытку или отправьте /cancel."}
        }
        reply = botReply{Text:fmt.Sprintf("Готово! Откройте чат с @%s и нажмите «%s». Для изменения ссылки или кнопки отправьте /setmenubutton.", username, button.Text)}
    case botFatherCmdSetCommands:
        reply, err = s.applySetCommands''')
path.write_text(src)
