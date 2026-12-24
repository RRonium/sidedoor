# SideDoor - https://sidedoor-q4h5.onrender.com/ (Deployment link)

**The hackathon dashboard for students: find them, prepare for them, track them.**
Powered by [TinyFish](https://www.tinyfish.ai).

Enter your college, year, team size and interests. SideDoor reads nine sources live (Unstop, Devfolio, Devpost, HackerEarth, Hack2skill, MLH, Luma, Reskilll and college sites), checks every registration link, and lists only what you can actually enter.

### What you get
- **All hackathons**: one list, ordered by plain facts you can read. No made-up scores.
- **Prep brief**: problem statements, judging criteria, rounds and submission rules, copied from the organiser's own page.
- **What won before**: earlier editions on Devpost, with the projects that won.
- **My hackathons**: save events, track your stage, keep notes and to-dos, and export the deadlines to your calendar.
- **Your calendar**: mark a hackathon or internship date, or add your own entry. SideDoor's reading keeps its label; a date you type is labelled as yours.
- **Optional account**: sign in with an email and password to keep saved hackathons and calendar entries on every device. Without one, they stay in your browser.
- **Insights and Compare**: counts across your list, and up to three events side by side.
- **Get hired**: hackathons and hiring challenges that can lead to a job, each with the exact sentence that says so.
- **Opportunities**: internships matched to your skills, plus Google Summer of Code, Outreachy and MLH Fellowship.

### Why trust it
Every fact links back to where it came from and when it was read. If a source fails, the app says so instead of filling the gap. Every web read goes through TinyFish.

### Run it
```bash
cp .env.example .env   # add your TINYFISH_API_KEY
make dev               # open http://localhost:5173
```
Accounts are hidden until two Supabase values are set; see `docs/DEPLOY.md`.

Deploy: Render → New → Blueprint → pick this repo → paste your key. See `docs/DEPLOY.md`.
