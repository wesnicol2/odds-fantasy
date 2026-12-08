import type {
  AdvisorDefense,
  AdvisorMatchup,
  AdvisorSignal,
  DefenseAdvisorResponse,
} from '../types';
import './defense-advisor.css';

interface AdvisorProps {
  payload: DefenseAdvisorResponse | null;
  loading: boolean;
  error: string | null;
  identityReady: boolean;
  onRefresh: () => void;
}

function number(value: number | null, digits = 2): string {
  return value === null ? '—' : value.toFixed(digits);
}

function timestamp(value: string | null): string {
  if (!value) return 'Unknown';
  // Date-only kickoff records have no time zone and must not shift to the preceding day.
  if (/^\d{4}-\d{2}-\d{2}$/.test(value)) return value;
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(parsed);
}

function statusLabel(status: string): string {
  return status.replace(/[_-]/g, ' ').replace(/^./, (value) => value.toUpperCase());
}

function SignalLabel({ label, signal }: { label: string; signal: AdvisorSignal }) {
  return (
    <span className={`advisor-signal ${signal.status === 'unknown' ? 'unknown' : ''}`}>
      {label}: <strong>{statusLabel(signal.status)}</strong>
      {signal.projected ? ' · Provisional' : ''}
    </span>
  );
}

function Ownership({ row }: { row: AdvisorDefense }) {
  return (
    <span className={`ownership ${row.availability}`}>
      {statusLabel(row.availability)}
      {row.availability === 'taken' && row.owner ? ` · ${row.owner}` : ''}
    </span>
  );
}

function Conflict({ matchup }: { matchup: AdvisorMatchup }) {
  if (matchup.conflict_players === null) {
    return <div className="advisor-conflict unknown">Starter conflict: Unknown</div>;
  }
  return (
    <div className={`advisor-conflict ${matchup.conflict_players.length ? 'warning' : ''}`}>
      {matchup.conflict_players.length
        ? `Starter conflict: ${matchup.conflict_players.join(', ')}`
        : 'No starter conflict found'}
      {matchup.conflict_basis === 'current_starters' ? (
        <span className="row-secondary">Current starters · provisional</span>
      ) : null}
    </div>
  );
}

function Market({ matchup }: { matchup: AdvisorMatchup }) {
  const total = matchup.implied_total;
  return (
    <div className="advisor-market">
      Market implied: <strong>{number(total, 1)}</strong>
      {total === null ? (
        <span className="row-secondary">Not available</span>
      ) : (
        <>
          {' · '}
          {matchup.book_count} {matchup.book_count === 1 ? 'book' : 'books'}
          {total < 18 ? <span className="advisor-market-low"> · Low total</span> : null}
          {total > 23 ? <span className="warning"> · High total — review</span> : null}
        </>
      )}
    </div>
  );
}

function Matchup({ matchup }: { matchup: AdvisorMatchup | undefined }) {
  if (!matchup) return <span className="unknown">Matchup unavailable</span>;
  const signals = [
    ['QB', matchup.qb],
    ['OL', matchup.ol],
    ['Coaching', matchup.coaching],
  ] as const;
  return (
    <div className="advisor-matchup">
      <div className="advisor-matchup-heading">
        <strong title={matchup.opponent ?? undefined}>
          {matchup.opponent_abbr || matchup.opponent || 'Opponent unknown'}
        </strong>
        <span>
          <strong>{number(matchup.recent_ppg)}</strong> recent PPG
          {matchup.recent_games > 0 ? ` · ${matchup.recent_games} games` : ''}
        </span>
      </div>
      <div className="advisor-context">
        <span>Recent trend: {matchup.trend === null ? '—' : number(matchup.trend)}</span>
        <span>Season rank: {matchup.season_rank === null ? '—' : `#${matchup.season_rank}`}</span>
        <span>Week score: {number(matchup.score)}</span>
      </div>
      <div className="advisor-signals">
        {signals.map(([label, signal]) => (
          <SignalLabel key={label} label={label} signal={signal} />
        ))}
      </div>
      <Conflict matchup={matchup} />
      <Market matchup={matchup} />
      <details className="advisor-evidence">
        <summary>Week {matchup.week} evidence</summary>
        {matchup.recent_scores?.length ? (
          <div>Recent scores (oldest first): {matchup.recent_scores.join(', ')}</div>
        ) : null}
        {matchup.game_date ? <div>Kickoff: {timestamp(matchup.game_date)}</div> : null}
        {signals.map(([label, signal]) => (
          <div key={label}>
            <strong>{label}:</strong> {signal.detail || 'No verified evidence available.'}
            {signal.source ? <span className="row-secondary">Source: {signal.source}</span> : null}
            {signal.as_of ? (
              <span className="row-secondary">Evidence date: {timestamp(signal.as_of)}</span>
            ) : null}
          </div>
        ))}
        {matchup.score_adjustments ? (
          <dl className="advisor-adjustments">
            <div>
              <dt>Base · 40 − weighted PPG</dt>
              <dd>{number(matchup.score_adjustments.base)}</dd>
            </div>
            <div>
              <dt>Decline bonus</dt>
              <dd>+{number(matchup.score_adjustments.decline_bonus)}</dd>
            </div>
            <div>
              <dt>QB bonus</dt>
              <dd>+{number(matchup.score_adjustments.qb_bonus)}</dd>
            </div>
            <div>
              <dt>OL bonus</dt>
              <dd>+{number(matchup.score_adjustments.ol_bonus)}</dd>
            </div>
            <div>
              <dt>Coaching bonus</dt>
              <dd>+{number(matchup.score_adjustments.coaching_bonus)}</dd>
            </div>
            <div>
              <dt>Starter conflict penalty</dt>
              <dd>−{number(matchup.score_adjustments.conflict_penalty)}</dd>
            </div>
            <div>
              <dt>Week score</dt>
              <dd>{number(matchup.score)}</dd>
            </div>
          </dl>
        ) : null}
      </details>
    </div>
  );
}

export function DefenseAdvisorView({
  payload,
  loading,
  error,
  identityReady,
  onRefresh,
}: AdvisorProps) {
  const weeks = payload?.weeks ?? [16, 17];
  return (
    <main className="decision-view defense-advisor-view" aria-label="Playoff defense advisor">
      <header className="decision-heading">
        <div>
          <span className="eyebrow">Playoff waiver planning</span>
          <h2>Defense advisor · Weeks {weeks.join(' & ')}</h2>
          <p>
            Rank both matchups together by recent offensive form and opponent situation. Higher
            score is better, with the weaker week weighted 75%. Market totals are context only; the
            score is not projected fantasy points.
          </p>
        </div>
        <div className="advisor-actions">
          {payload ? (
            <span className="decision-meta">
              {payload.season} season · Updated {timestamp(payload.as_of)}
            </span>
          ) : null}
          <button
            className="advisor-refresh"
            type="button"
            disabled={loading || !identityReady}
            onClick={onRefresh}
          >
            Refresh advisor
          </button>
        </div>
      </header>
      {!identityReady ? (
        <div className="empty-state">Choose a Sleeper league and team to load the advisor.</div>
      ) : null}
      {loading ? <div className="decision-loading">Loading playoff defense evidence…</div> : null}
      {error ? (
        <div className="error-state" role="alert">
          {error}
        </div>
      ) : null}
      {payload ? (
        <>
          {error ? (
            <p className="decision-note">
              Showing the last successful result for this team and data mode.
            </p>
          ) : null}
          {payload.issues.length > 0 ? (
            <details className="advisor-issues" open>
              <summary>Data coverage warnings ({payload.issues.length})</summary>
              <ul>
                {[...new Set(payload.issues)].map((issue) => (
                  <li key={issue}>{issue}</li>
                ))}
              </ul>
            </details>
          ) : null}
          <details className="advisor-method">
            <summary>Ranking method</summary>
            <p>{payload.note}</p>
            <p>
              Season rank is context only. Negative recent trend indicates declining scoring.
              Unknown evidence is not evidence of a clean opponent situation.
            </p>
          </details>
          <div className="decision-table-scroll">
            <table className="decision-table advisor-table" aria-label="Ranked playoff defenses">
              <thead>
                <tr>
                  <th scope="col">Rank</th>
                  <th scope="col">Defense / availability</th>
                  {weeks.map((week) => (
                    <th key={week} scope="col">
                      Week {week} matchup
                    </th>
                  ))}
                  <th scope="col" className="number">
                    Combined score
                  </th>
                </tr>
              </thead>
              <tbody>
                {payload.defenses.map((row) => (
                  <tr key={row.abbr}>
                    <td className="number">{row.rank ?? 'Unranked'}</td>
                    <td>
                      <strong>{row.abbr}</strong>
                      <span className="row-secondary">{row.defense}</span>
                      <Ownership row={row} />
                    </td>
                    {weeks.map((week) => (
                      <td key={week}>
                        <Matchup matchup={row.matchups.find((matchup) => matchup.week === week)} />
                      </td>
                    ))}
                    <td className="number primary-decision-value">{number(row.combined_score)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {payload.defenses.length === 0 ? (
            <div className="empty-state">No defense matchups were returned.</div>
          ) : null}
        </>
      ) : null}
    </main>
  );
}
