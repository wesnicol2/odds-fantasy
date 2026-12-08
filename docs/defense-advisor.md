# Defense Advisor — Feature Plan

## Purpose

The Defense Advisor identifies the best DST options to target for the fantasy
football playoffs. It is designed to surface edge — specifically the kind of
situational deterioration that season-long statistics hide and that less
attentive managers in a league will not have noticed.

The tool is intended to be run daily during the weeks leading up to the
playoffs, so the user can identify DSTs to pick up opportunistically when
another manager drops them in an earlier week.

---

## Scope

The user has a first-round bye. The only weeks that matter are **Week 16 and
Week 17**. Both weeks must be evaluated together: a DST that is elite in one
week but faces a top-five offense in the other is significantly less valuable
than one with clean matchups in both.

The output is a ranked list of all viable DSTs — not a forced single
recommendation. If one option clearly dominates both weeks it will be obvious
from the output, but the full ranked list is always shown so the user can make
informed decisions based on their specific roster situation.

---

## Core Philosophy

**Season-long rankings are noise for this use case.**

A team ranked 20th in points allowed season-long may have been a top-five
offense in weeks 1–10 and has since collapsed due to a QB injury, an OL
decimated by injuries, or a mid-season coaching change. That collapse is
exactly the edge being looked for — it has not yet been priced into the
mental models of other managers in the league who are looking at the same
season-average leaderboards.

All primary signals are therefore **recency-weighted**. The last 3–4 games
are what matter. Season rank is surfaced as context only — never as a
ranking input.

---

## Primary Ranking Signals

These signals determine the core ranking. All are evaluated for the specific
opponent the DST faces in Week 16 and Week 17.

### 1. Recent Offensive Form (Last 3–4 Games)

Points scored by the opponent offense over the last 3–4 completed games,
computed as a rolling average. This is the primary quantitative signal.

A team trending downward over recent weeks is more valuable than a team
that has been consistently bad all season and whose matchup is already
well-known to the league.

### 2. QB Situation

The specific quarterback expected to start in Weeks 16 and 17 for the
opponent offense. Situations that increase DST value:

- A confirmed backup QB starting (starter on IR or season-ending injury)
- A starter who is injured and playing through it at reduced effectiveness
- A starter who was benched mid-season for performance reasons
- A recent QB change that disrupts offensive rhythm or timing with receivers

The QB situation is week-specific — the same starter might be healthy in
Week 16 and limited in Week 17 or vice versa.

### 3. Offensive Line Health

Recent injuries to key offensive linemen, particularly:

- Starting tackles or guards on IR or week-to-week
- Multiple OL injuries creating a depleted unit
- A run-blocking unit that has degraded enough to affect game script

A compromised OL directly increases sack probability and forces the opponent
into third-and-long situations, both of which improve DST scoring outcomes.

### 4. Coaching Situation

Organizational instability on the opponent's coaching staff:

- Head coach fired mid-season; interim HC in place
- Offensive coordinator fired or resigned mid-season
- HC on an extreme hot seat in a contract year with no announcement yet
- Lame-duck situation where players and staff have mentally checked out

Teams in coaching chaos tend to run simplified, conservative offenses that
are easier to defend. Play-calling predictability increases. Players may also
be less motivated.

### 5. Two-Week Schedule Matchup

Both weeks must be evaluated. A strong Week 16 matchup paired with a poor
Week 17 matchup makes a DST significantly less attractive than one with
clean matchups in both weeks.

The schedule is fixed and known in advance. It is used as the structural
backbone onto which all other signals are layered.

---

## Cross-Cutting Concerns

### Conflict Detection

A DST should not be started against an opponent that fields one of the
user's own offensive starters. This creates a negative correlation ceiling:
if the DST scores big, the user's offensive player on that team was likely
shut down, and vice versa.

The user's projected starting lineup for Weeks 16 and 17 is pulled from
their Sleeper league. Any DST whose opponent includes a user starter is
flagged as a conflict. Conflicts are shown in the output but ranked lower;
the user can override if they choose.

### League Availability

Each DST is tagged as **Available** or **Taken** in the user's Sleeper
league. This affects waiver strategy:

- An available DST with a great two-week outlook is a direct add.
- A taken DST is noted for monitoring — if the owner drops them before
  Weeks 16–17, the user should be ready to pick them up immediately.

The tool is run daily specifically so the user can catch these drops as
they happen in Weeks 14 and 15.

---

## Supplementary Signal: Odds Implied Team Total

When a betting line exists for the specific game in question, the
odds-implied team total (derived from game total and spread) is surfaced
as a supplementary column in the output.

The implied total is not used as a ranking input. It serves two purposes:

1. **Confirmation:** An implied total below 18 for a team the algorithm
   already ranks highly adds conviction to that pick.
2. **Warning:** An implied total above 23 for a team the algorithm ranks
   highly warrants a second look — the market may be pricing in information
   (a returning player, weather, home-field advantage) not yet reflected
   in recent game logs.

The odds market is fast to react to injury news, so the implied total is
also a useful real-time signal for situations that broke after the most
recent game log data was collected.

---

## Output Structure

The output is a ranked table, one row per DST. All signals are visible
in the default view so the user can audit the ranking rather than just
trust a score.

Each row contains:

- DST name
- Week 16 opponent + that opponent's recent PPG (last 3–4 games)
- Week 17 opponent + that opponent's recent PPG (last 3–4 games)
- Two-week combined score (the primary sort key)
- QB situation flag (backup, limited, or clean)
- Coaching chaos flag (interim HC, fired OC, or clean)
- OL health flag (significant injuries or clean)
- Conflict flag (one of your starters on the opponent roster)
- Availability in league (taken or available)
- Odds implied total for W16 and W17 games (when available)
- Season-long offensive rank of each opponent (context only, not ranked on)

---

## AI Analysis Layer (Stretch Goal)

After the deterministic output is rendered, an asynchronous AI analysis
pass runs against the top-ranked DSTs (approximately 6–8).

### Purpose

The deterministic signals capture what can be measured. The AI layer
captures what can only be read — beat reporter observations, locker room
reporting, player social media posts, and narrative context that has not
yet been absorbed into statistics or lines.

### Search Strategy Per Opponent Team

For each of the top-ranked opponents (the offenses the target DSTs will
face), three categories of search are conducted:

**1. Team offense and coaching news**
Broad search for recent reporting on the team's offensive unit. This
includes but is not limited to: injury reports, scheme changes, play-calling
tendencies, coordinator decisions, locker room dynamics, and any reported
organizational friction. The search is not limited to injury news — a
coaching story is as relevant as an injury story.

**2. Key player social media**
For the starting QB, primary running back, and top receiver on each
opponent offense, public social media posts are searched (X/Twitter,
Instagram). The goal is to surface any significant personal life events,
public statements about the organization, or signals of mental or emotional
distraction that might affect performance. These are the kinds of signals
that beat reporters may not cover but that players themselves make public.

**3. Organizational news**
Any reporting about front office decisions, ownership pressure, coaching
contract status, or publicly reported dysfunction that might affect team
motivation or cohesion.

### AI Synthesis

A language model is given the full deterministic output for the DST plus
all retrieved search results. It produces:

- A 2–3 sentence narrative story for each top DST explaining why it ranks
  where it does, incorporating both the data signals and any relevant news
  or social media findings
- A confidence note: how much noise vs. signal was found
- An explicit note when nothing notable was found — a clean bill of health
  is itself a meaningful signal (stability, no hidden risk)
- An overall summary narrative identifying the clearest two-week play and
  any options worth monitoring

### Caching

AI analysis results are cached for several hours. The analysis does not
re-run on every page load. The cache timestamp is shown so the user knows
how fresh the narrative is.

### Transparency

AI-generated content is clearly labeled as such throughout the UI. It
supplements the deterministic ranking; it does not replace or override it.
The deterministic table is always the primary display.

---

## Daily Run Model

The tool is designed to be queried daily during the pre-playoff period.
On each run:

- Deterministic signals refresh from recent game data
- Odds lines update to reflect current market
- Availability updates from the live Sleeper league state
- AI analysis refreshes on its own cache schedule

The user's workflow is: run the tool each morning, check if any high-value
taken DSTs have been dropped, and act on waiver wire accordingly.

---

## Out of Scope

- Kicker analysis (separate feature, same framework applies)
- Regular-season week recommendations (this tool is playoff-window only)
- Projecting specific fantasy point totals for DSTs
- Automated waiver wire actions

---

## Initial implementation contract

The first release implements the deterministic advisor only. It is a separate
view inside Defenses, independent of the weekly market-derived defense
projection. The backend calculates all rankings.

For each opponent and target week, use the most recent four completed
regular-season games (minimum three), strictly before that week. Weight
scores from oldest to newest by 1, 2, 3, 4 (or 1, 2, 3). Team scoreboard
points include defense/special-teams scoring, so this is an offensive-form
proxy, not isolated offensive points. Compute the trend as the mean of the
latest two scores minus the mean of the earlier scores in the window.

The transparent, uncalibrated matchup index (higher is better) is:

- Base: 40 minus weighted recent PPG.
- Deterioration bonus: 20% of a negative trend's magnitude, capped at 2.
- QB adjustment: backup +2, limited +1, recent change +0.5.
- OL adjustment: significant verified disruption +1.5.
- Coaching adjustment: documented recent head-coach change +0.5.
- Offensive starter conflict: -2 for the matchup.

The two-week score is 75% of the weaker matchup index plus 25% of the
stronger. If either week has insufficient form or schedule data, the
combined score is unknown and that defense remains visible but unranked.
Neither availability, season rank nor supplementary betting lines enters
the index. These weights are judgment-based and are not calibrated to
historical DST fantasy scores.

Future starter conflicts use submitted target-week starters if available;
otherwise current submitted starters are explicitly labeled provisional.
Unknown injury/coaching evidence receives no adjustment; it is not a
claim that the offense is healthy. Future-week team context is provisional
until confirmed. Rumors, player motivation, or personal-life speculation
do not enter the deterministic ranking. AI narrative analysis remains a
separate stretch goal.

Public nflverse schedule/results, injury reports, offensive snap counts and
weekly roster injury-reserve status provide evidence independently of the sportsbook provider. Public datasets
use a four-hour persistent cache, are fetched independently, and obey the
existing Auto/Cache/Fresh mode. Sleeper supplies league ownership and starter
context. A schedule-only fallback cannot invent completed game scores; in
that case matchups remain visible but rankings without form are unknown.
Injury reports may describe a previous week; the dated evidence and future
status qualification remain visible. Head-coach change is based on reported
game listings; this first release does not have an independently verified
coordinator or organizational-instability feed.
