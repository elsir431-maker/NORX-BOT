# NORX BOT

بوت Discord يعمل بـ Python و discord.py.

## التشغيل
1. ثبّت Python 3.11 أو أحدث.
2. ثبّت الحزم: `pip install -r requirements.txt`
3. عيّن متغيرات البيئة:
   - `DISCORD_BOT_TOKEN`
   - `DISCORD_GUILD_ID`
4. فعّل من Discord Developer Portal:
   - Server Members Intent
   - Message Content Intent
5. شغّل: `python main.py`

## الأوامر الأساسية
- `/ping`, `/level`, `/leaderboard`
- `/welcome_set`
- `/ticket_setup`, `/ticket_close`
- `/reply_add`, `/reply_remove`
- `/currency_toggle` لتشغيل/إيقاف العملات
- `/currency_name`, `/coins`
- `/shop_add`, `/shop`, `/buy`
- `/command_list`

## صلاحيات Discord
لا تمنح Administrator إذا لم تكن تحتاجه. امنح البوت فقط:
- View Channels
- Send Messages
- Read Message History
- Embed Links
- Manage Channels (للتذاكر)
- Manage Roles (للمتجر، واجعل رتبة البوت أعلى من الرتب التي يبيعها)

## الأمان
- لا ترفع التوكن إلى GitHub أو ترسله في المحادثات.
- خزّن التوكن في Secrets / Environment Variables لدى الاستضافة.
- اجعل المستودع Private إذا أضفت أي إعدادات خاصة.
- فعّل HTTPS إذا أضفت لوحة ويب.
- خذ نسخة احتياطية من ملف قاعدة البيانات `norx.sqlite3`.

هذه نسخة بوت وظيفية أساسية وليست ضماناً بانعدام الثغرات. اختبرها في سيرفر تجريبي أولاً.
