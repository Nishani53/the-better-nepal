# The Better Nepal

Good, true stories from around the world, posted on the Facebook page twice a day.

- `stories.json`: the stories. Every one has a source. Read and change the words here.
- `cards/`: the finished pictures, ready to post.
- `choices/`: up to six numbered photos found for each story. To use another one, change `"pick": 1` for that story in `stories.json` and run **Prepare** again.
- `facts.py` and `facts.json`: data stories, drawn from World Bank numbers (every second good-news post). Code fills in every number.
- `days.json` and `days/`: special days and festivals, with a ready card for each. It takes the place of one normal post.
- `reels.json`: the reels (Monday, Wednesday, Friday). "guess" is Guess the country; "three" is three amazing places.
- `posted.json` and `posted-reels.json`: what has been posted. Do not edit.

**Use your own photo:** upload it to `photos/` as `my-` plus the story's id, for example `my-nepal-tigers.jpg`, and run **Prepare**.

**See a reel before it goes out:** Actions → 3 Reel → Run workflow, then download `reel-preview` from the finished run.

**Skip a story:** add `"skip": true` to it. **Stop all posting:** change the variable `POSTING` to `off` (Settings → Secrets and variables → Actions → Variables).

**One post a day instead of two:** add a variable `POSTS_A_DAY` with the value `1`.

**One 24-hour Story a day:** `daily_story.py` shares the best photo or reel from one to two weeks ago, about noon in Nepal. Turn it on with a variable `STORIES` = `on`, and off with `off`. **See one first:** Actions → 6 Daily Story → Run workflow, then download `story-preview`. `posted-stories.json` remembers what was shared. Do not edit.

**Move a photo:** add `"focus": [0.5, 0.3]` next to `"search"` (left to right, top to bottom, from 0 to 1).

## How it runs by itself

Two posts a day take turns: a **good-news story** from `stories.json`, then a **new place** that the robot finds (`auto.py`): the place from Wikidata, the facts from its Wikipedia article, a free photo from Wikimedia Commons, and a short caption by Gemini that is checked against the article. When the good-news stories run out, new places fill both posts, and old good news may return after six months. Reels also make themselves once `reels.json` is used up.

- `auto.json`: automatic posts so far. `rejected.json`: places it decided not to use, and why. `places.json`: the list it chooses from, renewed every four months.
- Secrets: `FB_PAGE_ID`, `FB_PAGE_TOKEN`, `GEMINI_API_KEY` (without this one it still works, with plainer captions). Variable: `POSTING` = `on`.
- If a run fails, GitHub sends an email. One failure now and then is normal: the next run tries again. "Facebook said 400 ... access token" means the token stopped working: make a new one and update the secret.

- **7 Check supplies** runs every Monday: new numbers from the World Bank, and an email if something runs low, a festival needs its new date, or Facebook's data access is about to end.

**Once a year:** add the new festival dates to `days.json` (`"dates": ["2027-10-10", "2028-..."]`). World days come back by themselves.

**Rules for stories:** true, positive, with a source. No politics, wars, religion or maps. Festival cards are only warm wishes.

Photos come from Wikimedia Commons under the free licence named in `photos.json` and in each post. Cards made from CC BY-SA photos are shared under the same licence. Fonts: Anton, Baloo 2 and Mukta (SIL Open Font License). Flags: flag-icons (MIT).
