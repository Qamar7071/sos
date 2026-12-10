# Silent Signal — SOS Web Dashboard

Camera se **SOS hand sign** detect hota hai → alert **automatic** WhatsApp, SMS aur Email par aapke emergency contacts ko chala jata hai (location + snapshot ke sath).

## 1. Run karna (Windows, Python 3.11 64-bit)
1. ZIP extract karein.
2. **`setup.bat`** ek dafa chalayein (packages install honge, PyTorch bara hai, thora time lagega).
3. **`RUN.bat`** chalayein → browser khud khul jayega: <http://127.0.0.1:5000>
   (Purani Tkinter app chahiye ho to `RUN_DESKTOP_OLD.bat`.)

## 2. Dashboard
| Tab | Kya hai |
|---|---|
| **Dashboard** | Live camera, 3-step "Signal for Help" guide (jo step camera pehchanta hai woh green hota hai), AI prediction bars, bara **SOS** button, contacts aur location |
| **Contacts** | **Naya number add karein** (name, relation, phone `+92…`, email), har contact ke liye WhatsApp / SMS / Email on/off, **Send test**, edit, pause, delete |
| **Settings** | Apna naam, message, auto-send, countdown, cooldown, Email (SMTP) aur Twilio keys |
| **History** | Har bheja / cancel hua alert aur har channel ka result |

## 3. SOS kaise trigger hota hai
1. **Signal for Help hand sign** (camera ke samne): ✋ palm dikhayein → 👍 thumb andar mor lein → ✊ ungliyan band kar ke thumb ko trap karein.
2. **AI model** gesture `help` ya `danger` (default 70% confidence, 3 baar lagatar).
3. Dashboard ka **SOS** button.

Detect hone par **5 second ka countdown** (galat detection cancel karne ke liye — "Cancel — I'm safe"). Phir message automatic sab active contacts ko jata hai. Countdown 0 karne se foran jata hai (Settings). Do alerts ke beech default 60s cooldown hai taa ke spam na ho.

Message example:
```
🚨 SOS ALERT — Silent Signal
Ali has signalled for HELP.
Detected: Signal for Help hand sign
Time: 10 Dec 2026, 08:34 PM
Location: https://maps.google.com/?q=24.860000,67.000000
I need help. Please contact me or call emergency services.
```
Email mein camera ka snapshot bhi attach hota hai.

## 4. Channels setup (Settings tab) — ek dafa
**Email (Gmail, free)**
1. Google Account → Security → 2-Step Verification ON.
2. Google Account → Security → **App passwords** → new password banayein.
3. Settings: SMTP host `smtp.gmail.com`, port `587`, aapka Gmail, aur woh App Password.

**SMS + WhatsApp (Twilio)**
1. <https://www.twilio.com> par account banayein → Console se **Account SID** aur **Auth Token** copy karein.
2. SMS: Twilio se ek phone number lein → "SMS from number" mein daalein. (Trial account mein sirf *verified* numbers par SMS jata hai.)
3. WhatsApp: Twilio Console → Messaging → *Try WhatsApp* (Sandbox). "WhatsApp from" = `whatsapp:+14155238886`. **Har contact ko ek dafa** apne WhatsApp se sandbox number par `join <code>` bhejna hoga. Production ke liye Twilio par apna WhatsApp sender approve karwayein.

**WhatsApp free option — CallMeBot**
Settings mein WhatsApp provider = *CallMeBot*. Har contact apne phone se `+34 644 66 32 62` par WhatsApp karein: `I allow callmebot to send me messages` → jo API key milti hai woh contact form mein "CallMeBot API key" mein daalein.

Har contact ke saath **Send test** dabayein aur check karein ke message aa gaya.

**Bina kisi key ke (fallback)** — agar automatic sending fail ho to "Send it yourself" box khulta hai: har contact ke liye **WhatsApp** / **Gmail** button, message aur location pehle se likhe hue. Bas Send dabana hota hai.

## 4b. Phone par use karna
1. Computer par **`RUN_PHONE.bat`** chalayein (Windows Firewall poochay to *Private networks* allow karein).
2. Console mein `PHONE (same Wi-Fi): https://192.168.x.x:PORT/?key=...` link aata hai — ye dashboard par "Open on your phone" card mein bhi hota hai (**Copy link**).
3. Phone (usi Wi-Fi par) mein link kholein → pehli dafa *Advanced → Proceed* (private certificate) → location **Allow**.
4. Phone par neeche tab bar, bara SOS button, aur 📞 15 / 🚑 1122 call buttons milte hain. Fallback mein WhatsApp aur Email apps seedhe khulti hain.

Note: camera detection **computer ke webcam** se hoti hai; phone remote control + GPS location + SOS button ka kaam karta hai. Key ke baghair Wi-Fi par koi aur dashboard nahi khol sakta.

## 5. Files
| File | Kaam |
|---|---|
| `web_app.py` | Flask server, camera loop, SOS countdown/auto-send |
| `sos_signal.py` | Signal-for-Help hand sign detector (MediaPipe hand landmarks) |
| `alerts.py` | Email (SMTP), SMS + WhatsApp (Twilio), WhatsApp (CallMeBot) |
| `storage.py` | Contacts, settings, alert history → `data/` folder (sirf aapke computer par) |
| `engine.py` | Trained Motion BiLSTM model (pehle `app.py` mein tha) |
| `templates/`, `static/` | Frontend (HTML/CSS/JS + SVG illustrations) |

## Zaroori baatein
- Ye student prototype hai — detection galat bhi ho sakti hai. Asli khatre mein **15 / 1122** (ya apne mulk ka emergency number) call karein.
- Dashboard sirf `127.0.0.1` par chalta hai (doosre computers se nahi khulta). Passwords/keys `data/settings.json` mein aapke computer par save hote hain — ye folder kisi ko share na karein (git mein ignore hai).
- Contacts ko pehle bata dein ke aap ne unhein emergency contact banaya hai.
- Agar model load na ho to bhi hand-sign detection aur SOS button kaam karte hain.
