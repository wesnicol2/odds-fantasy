import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { isCountMetric, metricLabel, sortMetrics } from './analysis/metrics';
import {
  fetchBestLineup,
  fetchDefenseAdvisor,
  fetchDefenses,
  fetchHealth,
  fetchLeagueResolution,
  fetchPlayerDetails,
  fetchProjections,
  MissingIdentityError,
} from './api/client';
import { AppSettings } from './components/AppSettings';
import { DashboardView } from './components/DashboardView';
import { DefenseAdvisorView } from './components/DefenseAdvisorView';
import { DefenseView } from './components/DefenseView';
import { type LeagueSelectionSummary, LeagueSetup } from './components/LeagueSetup';
import { LineupView } from './components/LineupView';
import { OddsLoadingDialog } from './components/OddsLoadingDialog';
import { PlayerComparisonInspector } from './components/PlayerComparisonInspector';
import { PlayerInspector } from './components/PlayerInspector';
import { PlayerRanking } from './components/PlayerRanking';
import { ProbabilityChart } from './components/ProbabilityChart';
import { StatProbabilityChart } from './components/StatProbabilityChart';
import { savedLeagueIdentity } from './identity';
import './navigation.css';
import {
  type DefenseHorizon,
  useWorkspaceStore,
  type WeekWindow,
  type WorkspaceView,
} from './state/workspace';
import type {
  BenchPressureRow,
  BuildInfo,
  ChartEvidence,
  DefenseAdvisorResponse,
  DefenseResponse,
  LineupResponse,
  PlayerOddsDetails,
  PlayerSearchCandidate,
  ProjectionPlayer,
  ProjectionResponse,
} from './types';

const views: ReadonlyArray<readonly [WorkspaceView, string]> = [
  ['dashboard', 'Dashboard'],
  ['players', 'Players'],
  ['defenses', 'Defenses'],
  ['lineup', 'Lineup'],
];

interface OddsLoadingState {
  token: number;
  label: string;
  completed: number;
  total: number;
}

interface StartSitComparison {
  challenger: string;
  starter: string;
  starterGap: number;
  manual?: boolean;
  week: WeekWindow;
}

function detailsKey(identity: string, mode: string, week: string, player: string): string {
  return `${identity}:${mode}:${week}:${player}`;
}

function defenseKey(identity: string, mode: string, week: string): string {
  return `${identity}:${mode}:${week}`;
}

function lineupKey(identity: string, mode: string, week: string, target: string): string {
  return `${identity}:${mode}:${week}:${target}`;
}

function routeFromLocation(): { view: WorkspaceView; week: WeekWindow; horizon: DefenseHorizon } {
  const params = new URLSearchParams(window.location.search);
  const requestedView = params.get('view');
  const view = views.some(([value]) => value === requestedView)
    ? (requestedView as WorkspaceView)
    : 'dashboard';
  const week = params.get('week') === 'next' ? 'next' : 'this';
  const horizon =
    view === 'defenses' && params.get('advisor') === 'playoffs' ? 'playoffs' : 'weekly';
  return { view, week, horizon };
}

function routeUrl(view: WorkspaceView, week: WeekWindow, horizon: DefenseHorizon): string {
  const url = new URL(window.location.href);
  url.search = '';
  if (view !== 'dashboard') {
    url.searchParams.set('view', view);
    url.searchParams.set('week', week);
    if (view === 'defenses' && horizon === 'playoffs') url.searchParams.set('advisor', 'playoffs');
  }
  return `${url.pathname}${url.search}`;
}

function buildTimestamp(value: string | null): string {
  if (!value) return 'unknown';
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toISOString().replace('T', ' ').replace('.000Z', ' UTC');
}

export function App() {
  const view = useWorkspaceStore((state) => state.view);
  const week = useWorkspaceStore((state) => state.week);
  const defenseHorizon = useWorkspaceStore((state) => state.defenseHorizon);
  const metric = useWorkspaceStore((state) => state.metric);
  const dataMode = useWorkspaceStore((state) => state.dataMode);
  const target = useWorkspaceStore((state) => state.targetFantasyPoints);
  const lineupTarget = useWorkspaceStore((state) => state.lineupTarget);
  const selectedPlayer = useWorkspaceStore((state) => state.selectedPlayer);
  const selectedPlayers = useWorkspaceStore((state) => state.selectedPlayers);
  const selectedPositions = useWorkspaceStore((state) => state.selectedPositions);
  const setView = useWorkspaceStore((state) => state.setView);
  const setWeek = useWorkspaceStore((state) => state.setWeek);
  const setDefenseHorizon = useWorkspaceStore((state) => state.setDefenseHorizon);
  const setMetric = useWorkspaceStore((state) => state.setMetric);
  const setDataMode = useWorkspaceStore((state) => state.setDataMode);
  const setTarget = useWorkspaceStore((state) => state.setTargetFantasyPoints);
  const setLineupTarget = useWorkspaceStore((state) => state.setLineupTarget);
  const selectPlayer = useWorkspaceStore((state) => state.selectPlayer);
  const setSelectedPlayers = useWorkspaceStore((state) => state.setSelectedPlayers);
  const setSelectedPositions = useWorkspaceStore((state) => state.setSelectedPositions);

  const [identity, setIdentity] = useState(savedLeagueIdentity);
  const [build, setBuild] = useState<BuildInfo | null>(null);
  const [setupOpen, setSetupOpen] = useState(() => !(identity.leagueId && identity.rosterId));
  const [leagueContext, setLeagueContext] = useState<string | null>(null);
  const [report, setReport] = useState<ProjectionResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [hoveredPlayer, setHoveredPlayer] = useState<string | null>(null);
  const [comparisonContext, setComparisonContext] = useState<StartSitComparison | null>(null);
  const [comparisonOptions, setComparisonOptions] = useState<Record<string, PlayerSearchCandidate>>(
    {},
  );
  const [detailsByKey, setDetailsByKey] = useState<Record<string, PlayerOddsDetails>>({});
  const [loadingDetailKeys, setLoadingDetailKeys] = useState<string[]>([]);
  const [defensePayload, setDefensePayload] = useState<DefenseResponse | null>(null);
  const [defenseLoading, setDefenseLoading] = useState(false);
  const [defenseError, setDefenseError] = useState<string | null>(null);
  const [advisorResult, setAdvisorResult] = useState<{
    key: string;
    payload: DefenseAdvisorResponse;
  } | null>(null);
  const [advisorLoading, setAdvisorLoading] = useState(false);
  const [advisorError, setAdvisorError] = useState<string | null>(null);
  const [advisorRefresh, setAdvisorRefresh] = useState(0);
  const [lineupPayload, setLineupPayload] = useState<LineupResponse | null>(null);
  const [lineupLoading, setLineupLoading] = useState(false);
  const [lineupError, setLineupError] = useState<string | null>(null);
  const [dashboardLineup, setDashboardLineup] = useState<LineupResponse | null>(null);
  const [dashboardDefensesThis, setDashboardDefensesThis] = useState<DefenseResponse | null>(null);
  const [dashboardDefensesNext, setDashboardDefensesNext] = useState<DefenseResponse | null>(null);
  const [dashboardLoading, setDashboardLoading] = useState(false);
  const [dashboardError, setDashboardError] = useState<string | null>(null);
  const [oddsLoading, setOddsLoading] = useState<OddsLoadingState | null>(null);
  const [oddsDialogVisible, setOddsDialogVisible] = useState(false);
  const [canceledLoadView, setCanceledLoadView] = useState<WorkspaceView | null>(null);
  const [refreshAttempt, setRefreshAttempt] = useState(0);
  const loadSequenceRef = useRef(0);
  const activeOddsLoadRef = useRef<{ token: number; controller: AbortController } | null>(null);
  const detailsRef = useRef<Record<string, PlayerOddsDetails>>({});
  const detailInflightRef = useRef(new Set<string>());
  const defensesRef = useRef<Record<string, DefenseResponse>>({});
  const advisorRef = useRef<Record<string, { payload: DefenseAdvisorResponse; loadedAt: number }>>(
    {},
  );
  const lineupsRef = useRef<Record<string, LineupResponse>>({});
  const initializedWeekRef = useRef<string | null>(null);
  const pendingComparisonRef = useRef<{
    week: WeekWindow;
    players: string[];
    selected: string;
  } | null>(null);

  const identityReady = Boolean(identity.leagueId && identity.rosterId);
  const identityKey = `${identity.leagueId ?? ''}:${identity.rosterId ?? ''}`;

  const advisorKey = `${identityKey}:${dataMode}`;
  const advisorPayload = advisorResult?.key === advisorKey ? advisorResult.payload : null;
  const advisorActive = view === 'defenses' && defenseHorizon === 'playoffs';

  // Only the active, primary page fetch owns the modal. Player evidence preloads
  // stay nonblocking, and a stale request cannot close a newer loading session.
  const beginOddsLoad = useCallback((controller: AbortController, label: string, total = 0) => {
    const token = ++loadSequenceRef.current;
    activeOddsLoadRef.current = { token, controller };
    setCanceledLoadView(null);
    setOddsLoading({ token, label, completed: 0, total });
    return {
      advance: () => {
        if (controller.signal.aborted) return;
        setOddsLoading((current) =>
          current?.token === token ? { ...current, completed: current.completed + 1 } : current,
        );
      },
      finish: () => {
        if (activeOddsLoadRef.current?.token !== token) return;
        activeOddsLoadRef.current = null;
        setOddsLoading(null);
      },
    };
  }, []);

  const cancelOddsLoad = useCallback(() => {
    const active = activeOddsLoadRef.current;
    if (!active) return;
    active.controller.abort();
    activeOddsLoadRef.current = null;
    setOddsLoading(null);
    setLoading(false);
    setDefenseLoading(false);
    setAdvisorLoading(false);
    setLineupLoading(false);
    setDashboardLoading(false);
    setCanceledLoadView(view);
  }, [view]);

  // Short cache hits should never flash a modal.
  const loadingToken = oddsLoading?.token;
  useEffect(() => {
    if (loadingToken === undefined) {
      setOddsDialogVisible(false);
      return;
    }
    const timeout = window.setTimeout(() => setOddsDialogVisible(true), 250);
    return () => window.clearTimeout(timeout);
  }, [loadingToken]);

  const navigateTo = useCallback(
    (nextView: WorkspaceView, nextWeek: WeekWindow = week, horizon: DefenseHorizon = 'weekly') => {
      setCanceledLoadView(null);
      setView(nextView);
      setDefenseHorizon(nextView === 'defenses' ? horizon : 'weekly');
      if (nextView !== 'dashboard') setWeek(nextWeek);
      window.history.pushState({}, '', routeUrl(nextView, nextWeek, horizon));
      window.scrollTo({ top: 0 });
    },
    [setDefenseHorizon, setView, setWeek, week],
  );

  const loadPlayerDetails = useCallback(
    async (name: string) => {
      if (!identityReady) return;
      const key = detailsKey(identityKey, dataMode, week, name);
      if (detailsRef.current[key] || detailInflightRef.current.has(key)) return;
      detailInflightRef.current.add(key);
      setLoadingDetailKeys((current) => [...current, key]);
      try {
        const payload = await fetchPlayerDetails(
          name,
          week,
          dataMode,
          comparisonOptions[name]?.id || undefined,
        );
        detailsRef.current = { ...detailsRef.current, [key]: payload };
        setDetailsByKey(detailsRef.current);
      } catch (reason) {
        console.error(`Could not load evidence for ${name}`, reason);
      } finally {
        detailInflightRef.current.delete(key);
        setLoadingDetailKeys((current) => current.filter((value) => value !== key));
      }
    },
    [comparisonOptions, dataMode, identityKey, identityReady, week],
  );

  useEffect(() => {
    const controller = new AbortController();
    fetchHealth(controller.signal)
      .then((payload) => setBuild(payload.build))
      .catch(() => {
        if (!controller.signal.aborted) setBuild(null);
      });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    const syncRoute = () => {
      const route = routeFromLocation();
      setCanceledLoadView(null);
      setView(route.view);
      setDefenseHorizon(route.horizon);
      if (route.view !== 'dashboard') setWeek(route.week);
    };
    syncRoute();
    window.addEventListener('popstate', syncRoute);
    return () => window.removeEventListener('popstate', syncRoute);
  }, [setDefenseHorizon, setView, setWeek]);

  useEffect(() => {
    if (!identity.leagueId || !identity.rosterId) {
      setLeagueContext(null);
      return;
    }

    const controller = new AbortController();
    fetchLeagueResolution(identity.leagueId, controller.signal)
      .then((payload) => {
        const team = payload.teams.find(
          (row) => String(row.roster_id) === String(identity.rosterId),
        );
        const leagueName = payload.name || identity.leagueId;
        const teamName = team?.team_name || team?.display_name || `Team ${identity.rosterId}`;
        setLeagueContext(`${leagueName} · ${teamName}`);
      })
      .catch(() => {
        if (!controller.signal.aborted) setLeagueContext(null);
      });
    return () => controller.abort();
  }, [identity.leagueId, identity.rosterId]);

  useEffect(() => {
    // Retry intentionally invalidates this request without changing its API parameters.
    void refreshAttempt;
    if (view !== 'players') {
      setLoading(false);
      return;
    }
    if (!identityReady) {
      setLoading(false);
      setReport(null);
      setError(null);
      return;
    }

    const controller = new AbortController();
    const progress = beginOddsLoad(
      controller,
      `Loading ${week === 'this' ? 'this week' : 'next week'} player odds`,
    );
    setLoading(true);
    setError(null);

    fetchProjections(week, dataMode, controller.signal)
      .then((payload) => {
        setReport(payload);
        const initializationKey = `${identityKey}:${week}`;
        if (initializedWeekRef.current !== initializationKey) {
          const positions = [
            ...new Set(payload.players.map((player) => player.pos).filter(Boolean)),
          ];
          const graphed = payload.players
            .filter((player) => player.curve.length > 0)
            .map((player) => player.name);
          setSelectedPositions(positions);
          setSelectedPlayers(graphed);
          initializedWeekRef.current = initializationKey;
        }

        const pendingComparison = pendingComparisonRef.current;
        if (pendingComparison?.week === week) {
          const validPlayers = pendingComparison.players.filter((name) =>
            payload.players.some((player) => player.name === name),
          );
          setSelectedPlayers(validPlayers);
          selectPlayer(
            payload.players.some((player) => player.name === pendingComparison.selected)
              ? pendingComparison.selected
              : (validPlayers[0] ?? null),
          );
          pendingComparisonRef.current = null;
          return;
        }

        const currentSelectedPlayer = useWorkspaceStore.getState().selectedPlayer;
        if (!payload.players.some((player) => player.name === currentSelectedPlayer)) {
          selectPlayer(
            payload.players.find((player) => player.has_projection)?.name ??
              payload.players[0]?.name ??
              null,
          );
        }
      })
      .catch((reason: unknown) => {
        if (controller.signal.aborted) return;
        if (reason instanceof MissingIdentityError) {
          setSetupOpen(true);
          setError(null);
        } else {
          setError(reason instanceof Error ? reason.message : 'Could not load projections.');
        }
      })
      .finally(() => {
        progress.finish();
        if (!controller.signal.aborted) setLoading(false);
      });

    return () => {
      controller.abort();
      progress.finish();
    };
  }, [
    beginOddsLoad,
    refreshAttempt,
    dataMode,
    identityKey,
    identityReady,
    week,
    view,
    selectPlayer,
    setSelectedPlayers,
    setSelectedPositions,
  ]);

  useEffect(() => {
    if (view !== 'players' || !selectedPlayer) return;
    void loadPlayerDetails(selectedPlayer);
  }, [selectedPlayer, loadPlayerDetails, view]);

  useEffect(() => {
    if (
      view !== 'players' ||
      !comparisonContext ||
      comparisonContext.week !== week ||
      report?.week !== week ||
      !report.players.some((player) => player.name === comparisonContext.challenger) ||
      !report.players.some((player) => player.name === comparisonContext.starter)
    )
      return;
    void loadPlayerDetails(comparisonContext.challenger);
    void loadPlayerDetails(comparisonContext.starter);
  }, [comparisonContext, loadPlayerDetails, report, view, week]);

  useEffect(() => {
    if (view !== 'players' || metric === 'fantasy_points') return;
    for (const player of selectedPlayers) void loadPlayerDetails(player);
  }, [metric, selectedPlayers, loadPlayerDetails, view]);

  useEffect(() => {
    // Retry intentionally invalidates this request without changing its API parameters.
    void refreshAttempt;
    if (view !== 'defenses' || defenseHorizon !== 'weekly' || !identityReady) {
      setDefenseLoading(false);
      return;
    }
    const key = defenseKey(identityKey, dataMode, week);
    const cached = defensesRef.current[key];
    if (cached) {
      setDefensePayload(cached);
      setDefenseError(null);
      setDefenseLoading(false);
      return;
    }

    const controller = new AbortController();
    const progress = beginOddsLoad(
      controller,
      `Loading ${week === 'this' ? 'this week' : 'next week'} defense odds`,
    );
    setDefenseLoading(true);
    setDefenseError(null);
    fetchDefenses(week, dataMode, controller.signal)
      .then((payload) => {
        defensesRef.current = { ...defensesRef.current, [key]: payload };
        setDefensePayload(payload);
      })
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) {
          setDefenseError(reason instanceof Error ? reason.message : 'Could not load defenses.');
        }
      })
      .finally(() => {
        progress.finish();
        if (!controller.signal.aborted) setDefenseLoading(false);
      });
    return () => {
      controller.abort();
      progress.finish();
    };
  }, [
    beginOddsLoad,
    dataMode,
    defenseHorizon,
    identityKey,
    identityReady,
    refreshAttempt,
    view,
    week,
  ]);

  useEffect(() => {
    void refreshAttempt;
    void advisorRefresh;
    if (!advisorActive || !identityReady) {
      setAdvisorLoading(false);
      return;
    }

    const cached = advisorRef.current[advisorKey];
    // This advisor is a daily monitoring tool: navigation reuses only recent
    // results, and the explicit Refresh button can always request new data.
    if (cached && Date.now() - cached.loadedAt < 5 * 60_000) {
      setAdvisorResult({ key: advisorKey, payload: cached.payload });
      setAdvisorError(null);
      setAdvisorLoading(false);
      return;
    }

    const controller = new AbortController();
    const progress = beginOddsLoad(controller, 'Loading playoff defense advisor');
    setAdvisorLoading(true);
    setAdvisorError(null);
    fetchDefenseAdvisor(dataMode, controller.signal)
      .then((payload) => {
        if (controller.signal.aborted) return;
        advisorRef.current[advisorKey] = { payload, loadedAt: Date.now() };
        setAdvisorResult({ key: advisorKey, payload });
      })
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) {
          setAdvisorError(
            reason instanceof Error ? reason.message : 'Could not load playoff advisor.',
          );
        }
      })
      .finally(() => {
        progress.finish();
        if (!controller.signal.aborted) setAdvisorLoading(false);
      });
    return () => {
      controller.abort();
      progress.finish();
    };
  }, [
    advisorActive,
    advisorKey,
    advisorRefresh,
    beginOddsLoad,
    dataMode,
    identityReady,
    refreshAttempt,
  ]);

  useEffect(() => {
    // Retry intentionally invalidates this request without changing its API parameters.
    void refreshAttempt;
    if (view !== 'lineup' || !identityReady) return;
    const key = lineupKey(identityKey, dataMode, week, lineupTarget);
    const cached = lineupsRef.current[key];
    if (cached) {
      setLineupPayload(cached);
      setLineupError(null);
      setLineupLoading(false);
      return;
    }

    const controller = new AbortController();
    const progress = beginOddsLoad(controller, 'Building lineup from sportsbook odds');
    setLineupLoading(true);
    setLineupError(null);
    fetchBestLineup(week, lineupTarget, dataMode, controller.signal)
      .then((payload) => {
        lineupsRef.current = { ...lineupsRef.current, [key]: payload };
        setLineupPayload(payload);
      })
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) {
          setLineupError(reason instanceof Error ? reason.message : 'Could not build lineup.');
        }
      })
      .finally(() => {
        progress.finish();
        if (!controller.signal.aborted) setLineupLoading(false);
      });
    return () => {
      controller.abort();
      progress.finish();
    };
  }, [
    beginOddsLoad,
    dataMode,
    identityKey,
    identityReady,
    lineupTarget,
    refreshAttempt,
    view,
    week,
  ]);

  useEffect(() => {
    // Retry intentionally invalidates this request without changing its API parameters.
    void refreshAttempt;
    if (view !== 'dashboard' || !identityReady) {
      setDashboardLoading(false);
      return;
    }

    const controller = new AbortController();
    const progress = beginOddsLoad(controller, 'Refreshing dashboard odds', 3);
    setDashboardLoading(true);
    setDashboardError(null);

    const loadDefense = async (targetWeek: WeekWindow) => {
      const key = defenseKey(identityKey, dataMode, targetWeek);
      const cached = defensesRef.current[key];
      if (cached) return cached;
      const payload = await fetchDefenses(targetWeek, dataMode, controller.signal);
      defensesRef.current = { ...defensesRef.current, [key]: payload };
      return payload;
    };

    const loadMidLineup = async () => {
      const key = lineupKey(identityKey, dataMode, 'this', 'mid');
      const cached = lineupsRef.current[key];
      if (cached) return cached;
      const payload = await fetchBestLineup('this', 'mid', dataMode, controller.signal);
      lineupsRef.current = { ...lineupsRef.current, [key]: payload };
      return payload;
    };

    const loadDashboard = async () => {
      const nextDefensePromise = loadDefense('next').then((payload) => {
        progress.advance();
        return payload;
      });
      const lineup = await loadMidLineup();
      progress.advance();
      const thisDefense = await loadDefense('this');
      progress.advance();
      const nextDefense = await nextDefensePromise;
      return { lineup, thisDefense, nextDefense };
    };

    loadDashboard()
      .then(({ lineup, thisDefense, nextDefense }) => {
        setDashboardLineup(lineup);
        setDashboardDefensesThis(thisDefense);
        setDashboardDefensesNext(nextDefense);
      })
      .catch((reason: unknown) => {
        if (controller.signal.aborted) return;
        if (reason instanceof MissingIdentityError) {
          setSetupOpen(true);
          setDashboardError(null);
        } else {
          setDashboardError(
            reason instanceof Error ? reason.message : 'Could not build dashboard.',
          );
        }
      })
      .finally(() => {
        progress.finish();
        if (!controller.signal.aborted) setDashboardLoading(false);
      });

    return () => {
      controller.abort();
      progress.finish();
    };
  }, [beginOddsLoad, dataMode, identityKey, identityReady, refreshAttempt, view]);

  const rosterPlayers = report?.players ?? [];
  // On-demand comparisons can use a player outside the owned Sleeper roster.
  // The server supplies the projection; React only presents its already-fitted curve.
  const players = useMemo<ProjectionPlayer[]>(() => {
    const owned = report?.players ?? [];
    return [
      ...owned,
      ...Object.values(comparisonOptions)
        .filter((candidate) => !owned.some((player) => player.name === candidate.name))
        .map((candidate) => {
          const detail = detailsByKey[detailsKey(identityKey, dataMode, week, candidate.name)];
          const projection = detail?.projection;
          return {
            name: candidate.name,
            alias: candidate.name,
            pos: candidate.pos,
            team: candidate.team,
            floor: projection?.floor ?? null,
            mid: projection?.mid ?? null,
            ceiling: projection?.ceiling ?? null,
            mean: projection?.mean ?? null,
            curve: projection?.curve ?? [],
            books_used: detail?.books?.length ?? 0,
            markets_used: Object.keys(detail?.markets ?? {}).length,
            has_projection: Boolean(projection),
            projection_note: detail?.projection_note ?? null,
            ...(detail?.data_status ? { data_status: detail.data_status } : {}),
            ...(detail?.data_issues ? { data_issues: detail.data_issues } : {}),
          };
        }),
    ];
  }, [report, comparisonOptions, detailsByKey, identityKey, dataMode, week]);
  const selected = players.find((player) => player.name === selectedPlayer) ?? null;
  const selectedDetails = selectedPlayer
    ? (detailsByKey[detailsKey(identityKey, dataMode, week, selectedPlayer)] ?? null)
    : null;
  const selectedDetailsLoading = selectedPlayer
    ? loadingDetailKeys.includes(detailsKey(identityKey, dataMode, week, selectedPlayer))
    : false;
  const comparisonChallenger = comparisonContext
    ? (players.find((player) => player.name === comparisonContext.challenger) ?? null)
    : null;
  const comparisonStarter = comparisonContext
    ? (players.find((player) => player.name === comparisonContext.starter) ?? null)
    : null;
  const activeComparison =
    comparisonContext &&
    comparisonContext.week === week &&
    comparisonChallenger &&
    comparisonStarter
      ? {
          context: comparisonContext,
          challenger: comparisonChallenger,
          starter: comparisonStarter,
          challengerDetails:
            detailsByKey[detailsKey(identityKey, dataMode, week, comparisonContext.challenger)] ??
            null,
          starterDetails:
            detailsByKey[detailsKey(identityKey, dataMode, week, comparisonContext.starter)] ??
            null,
          detailsLoading: [comparisonContext.challenger, comparisonContext.starter].some((name) =>
            loadingDetailKeys.includes(detailsKey(identityKey, dataMode, week, name)),
          ),
        }
      : null;

  const availableMetrics = useMemo(() => {
    const metrics = new Set<string>(['fantasy_points']);
    for (const player of selectedPlayers) {
      const details = detailsByKey[detailsKey(identityKey, dataMode, week, player)];
      if (!details) continue;
      for (const key of Object.keys(details.markets)) metrics.add(key);
    }
    if (selectedDetails) {
      for (const key of Object.keys(selectedDetails.markets)) metrics.add(key);
    }
    return sortMetrics([...metrics]);
  }, [dataMode, detailsByKey, identityKey, selectedDetails, selectedPlayers, week]);

  const graphSeries = useMemo(() => {
    if (metric === 'fantasy_points') {
      return players
        .filter(
          (player) =>
            player.curve.length > 0 &&
            selectedPlayers.includes(player.name) &&
            selectedPositions.includes(player.pos),
        )
        .map((player) => ({
          id: player.name,
          label: player.name,
          points: player.curve.map((point) => ({ x: point.x, probability: point.survival })),
        }));
    }

    return players
      .filter(
        (player) => selectedPlayers.includes(player.name) && selectedPositions.includes(player.pos),
      )
      .flatMap((player) => {
        const market =
          detailsByKey[detailsKey(identityKey, dataMode, week, player.name)]?.markets[metric];
        if (!market?.graph.points.length) return [];
        return [
          {
            id: player.name,
            label: player.name,
            points: market.graph.points,
            kind: market.graph.kind,
          },
        ];
      });
  }, [
    dataMode,
    detailsByKey,
    identityKey,
    metric,
    players,
    selectedPlayers,
    selectedPositions,
    week,
  ]);

  const chartEvidence: ChartEvidence | null = useMemo(() => {
    if (!selectedPlayer || metric === 'fantasy_points') return null;
    const market = selectedDetails?.markets[metric];
    if (!market) return null;
    return { playerId: selectedPlayer, anchors: market.anchors, lines: market.lines };
  }, [metric, selectedDetails, selectedPlayer]);

  const toggleComparedPlayer = (name: string) => {
    setSelectedPlayers(
      selectedPlayers.includes(name)
        ? selectedPlayers.filter((player) => player !== name)
        : [...selectedPlayers, name],
    );
  };

  const startManualComparison = () => {
    const left = rosterPlayers.find((player) => player.name === selectedPlayer) ?? rosterPlayers[0];
    const right = rosterPlayers.find((player) => player.name !== left?.name);
    if (!left || !right) return;
    setComparisonContext({
      challenger: left.name,
      starter: right.name,
      starterGap: 0,
      manual: true,
      week,
    });
    setSelectedPlayers([left.name, right.name]);
    setSelectedPositions([...new Set([left.pos, right.pos])]);
    setMetric('fantasy_points');
    selectPlayer(left.name);
  };

  const replaceComparisonPlayer = (
    side: 'challenger' | 'starter',
    candidate: PlayerSearchCandidate,
  ) => {
    if (!comparisonContext) return;
    const other = side === 'challenger' ? comparisonContext.starter : comparisonContext.challenger;
    if (candidate.name === other) return;
    const rosterMatch = rosterPlayers.some((player) => player.name === candidate.name);
    setComparisonOptions((current) => ({
      ...current,
      [candidate.name]: { ...candidate, id: rosterMatch ? '' : candidate.id },
    }));
    setComparisonContext({
      ...comparisonContext,
      [side]: candidate.name,
      starterGap: 0,
      manual: true,
    });
    setSelectedPlayers(side === 'challenger' ? [candidate.name, other] : [other, candidate.name]);
    const otherPosition = players.find((player) => player.name === other)?.pos;
    setSelectedPositions([
      ...new Set([candidate.pos, otherPosition].filter((value): value is string => Boolean(value))),
    ]);
    selectPlayer(candidate.name);
    setMetric('fantasy_points');
  };

  const togglePosition = (position: string) => {
    setSelectedPositions(
      selectedPositions.includes(position)
        ? selectedPositions.filter((value) => value !== position)
        : [...selectedPositions, position],
    );
  };

  const compareBenchPlayer = (pressure: BenchPressureRow) => {
    const comparison = [pressure.name, pressure.displaces].filter((name): name is string =>
      Boolean(name),
    );
    pendingComparisonRef.current = {
      week: 'this',
      players: [...new Set(comparison)],
      selected: pressure.name,
    };
    setComparisonContext(
      pressure.displaces
        ? {
            challenger: pressure.name,
            starter: pressure.displaces,
            starterGap: pressure.direct_fp_gap ?? pressure.delta_to_lineup,
            week: 'this',
          }
        : null,
    );
    setMetric('fantasy_points');
    navigateTo('players', 'this');
  };

  const completeLeagueSetup = (summary: LeagueSelectionSummary) => {
    detailsRef.current = {};
    detailInflightRef.current.clear();
    defensesRef.current = {};
    advisorRef.current = {};
    lineupsRef.current = {};
    initializedWeekRef.current = null;
    pendingComparisonRef.current = null;
    setComparisonContext(null);
    setComparisonOptions({});
    setDetailsByKey({});
    setLoadingDetailKeys([]);
    setDefensePayload(null);
    setAdvisorResult(null);
    setLineupPayload(null);
    setDashboardLineup(null);
    setDashboardDefensesThis(null);
    setDashboardDefensesNext(null);
    setReport(null);
    setLeagueContext(`${summary.leagueName} · ${summary.teamName}`);
    setIdentity(savedLeagueIdentity());
    setSetupOpen(false);
  };

  const fantasyPointsMetric = metric === 'fantasy_points';
  const activeMetricLabel = metricLabel(metric);
  const highGranularityMetric =
    !fantasyPointsMetric &&
    isCountMetric(metric) &&
    ['player_receptions', 'player_kicking_points'].includes(metric);
  const lowGranularityMetric =
    !fantasyPointsMetric && isCountMetric(metric) && !highGranularityMetric;
  const activeLoading =
    view === 'dashboard'
      ? dashboardLoading
      : view === 'players'
        ? loading
        : view === 'defenses'
          ? advisorActive
            ? advisorLoading
            : defenseLoading
          : lineupLoading;
  const activeRatelimit =
    view === 'dashboard'
      ? (dashboardLineup?.ratelimit ?? dashboardDefensesNext?.ratelimit)
      : view === 'players'
        ? report?.ratelimit
        : view === 'defenses'
          ? advisorActive
            ? advisorPayload?.ratelimit
            : defensePayload?.ratelimit
          : lineupPayload?.ratelimit;

  const rankingPane = (
    <aside key="ranking" className="ranking-pane" aria-label="Player ranking">
      <div className="pane-heading">
        <span className="eyebrow">Ranking</span>
        <h2>{target === null ? 'Roster projections' : `Target · ${target.toFixed(1)} FP`}</h2>
      </div>
      {error ? <div className="error-state">{error}</div> : null}
      {!error && report?.message ? <div className="status-note">{report.message}</div> : null}
      {!identityReady ? (
        <div className="empty-state">Choose a Sleeper league and team to load projections.</div>
      ) : null}
      {!error && !loading && identityReady ? (
        <PlayerRanking
          players={rosterPlayers}
          target={fantasyPointsMetric ? target : null}
          selectedPlayer={selectedPlayer}
          comparedPlayers={selectedPlayers}
          selectedPositions={selectedPositions}
          hoveredPlayer={hoveredPlayer}
          onSelectPlayer={selectPlayer}
          onStartComparison={startManualComparison}
          onToggleComparedPlayer={toggleComparedPlayer}
          onTogglePosition={togglePosition}
          onSelectAll={() =>
            setSelectedPlayers(
              rosterPlayers.filter((player) => player.curve.length).map((player) => player.name),
            )
          }
          onSelectNone={() => setSelectedPlayers([])}
          onHoverPlayer={setHoveredPlayer}
        />
      ) : null}
    </aside>
  );

  const analysisPane = (
    <section key="analysis" className="analysis-pane" aria-label="Probability analysis">
      <div className="pane-heading split">
        <div>
          <span className="eyebrow">Probability</span>
          <h2>
            {fantasyPointsMetric
              ? `${activeMetricLabel} distribution`
              : lowGranularityMetric
                ? `${activeMetricLabel} thresholds`
                : `${activeMetricLabel} distribution`}
          </h2>
          <p className="pane-description">
            {fantasyPointsMetric
              ? 'Chance of landing in each one-point fantasy-score bucket.'
              : lowGranularityMetric
                ? `Chance of meeting or exceeding each ${activeMetricLabel.toLowerCase()} count threshold.`
                : highGranularityMetric
                  ? `Chance of each exact ${activeMetricLabel.toLowerCase()} value; the line is smoothed only between integer outcomes.`
                  : `Probability density across the fitted ${activeMetricLabel.toLowerCase()} distribution.`}
          </p>
        </div>
        {fantasyPointsMetric ? (
          <div className="target-controls">
            <label className="target-control">
              <span>Target FP</span>
              <input
                type="number"
                inputMode="decimal"
                step="0.5"
                value={target ?? ''}
                placeholder="Set"
                onChange={(event) => {
                  const value = event.target.value;
                  setTarget(value === '' ? null : Number(value));
                }}
              />
            </label>
            {target !== null ? (
              <button className="clear-target" type="button" onClick={() => setTarget(null)}>
                Clear
              </button>
            ) : null}
          </div>
        ) : null}
      </div>

      <fieldset className="metric-strip">
        <legend className="sr-only">Probability metric</legend>
        {availableMetrics.map((value) => (
          <button
            key={value}
            type="button"
            className={metric === value ? 'active' : ''}
            onClick={() => setMetric(value)}
          >
            {metricLabel(value)}
          </button>
        ))}
      </fieldset>

      <div className="chart-instruction">
        {fantasyPointsMetric
          ? target === null
            ? 'Click and drag in the chart to set a target.'
            : 'Drag the dashed target line or type an exact value.'
          : lowGranularityMetric
            ? `Each thermometer shows P(${activeMetricLabel} ≥ threshold); player markers are fitted probabilities derived from sportsbook lines.`
            : 'Exact sportsbook thresholds are marked on the x-axis. Consensus P(≥x) anchors remain in the inspector because this chart shows P(x).'}
      </div>
      {fantasyPointsMetric ? (
        <ProbabilityChart
          series={graphSeries}
          target={target}
          activePlayerId={hoveredPlayer ?? selectedPlayer}
          metric={metric}
          xAxisName={activeMetricLabel}
          yAxisName={`P(${activeMetricLabel} = x)`}
          targetEnabled
          onTargetChange={setTarget}
          onPlayerHover={setHoveredPlayer}
          onPlayerSelect={selectPlayer}
        />
      ) : (
        <StatProbabilityChart
          series={graphSeries}
          activePlayerId={hoveredPlayer ?? selectedPlayer}
          metric={metric}
          xAxisName={activeMetricLabel}
          evidence={chartEvidence}
          onPlayerHover={setHoveredPlayer}
          onPlayerSelect={selectPlayer}
        />
      )}
    </section>
  );

  const inspectorPane = (
    <aside key="inspector" className="inspector-pane" aria-label="Player inspector">
      <div className="pane-heading">
        <span className="eyebrow">Inspector</span>
      </div>
      {activeComparison ? (
        <PlayerComparisonInspector
          challenger={activeComparison.challenger}
          starter={activeComparison.starter}
          challengerDetails={activeComparison.challengerDetails}
          starterDetails={activeComparison.starterDetails}
          detailsLoading={activeComparison.detailsLoading}
          starterGap={activeComparison.context.starterGap}
          manualComparison={Boolean(activeComparison.context.manual)}
          rosterPlayers={rosterPlayers}
          onReplacePlayer={replaceComparisonPlayer}
          target={target}
          metric={metric}
          onMetricChange={setMetric}
          onExit={() => setComparisonContext(null)}
        />
      ) : (
        <PlayerInspector
          player={selected}
          target={target}
          metric={metric}
          details={selectedDetails}
          detailsLoading={selectedDetailsLoading}
          onMetricChange={setMetric}
        />
      )}
    </aside>
  );

  return (
    <div className="app-frame">
      <header className="topbar">
        <div>
          <div className="eyebrow">Decision support</div>
          <h1>Odds Fantasy</h1>
          {leagueContext ? <div className="league-context">{leagueContext}</div> : null}
        </div>
        <div className="header-status">
          {activeLoading ? <span className="loading-dot">Updating…</span> : null}
          {!activeLoading && activeRatelimit ? <span>{activeRatelimit}</span> : null}
          <AppSettings
            dataMode={dataMode}
            onDataModeChange={setDataMode}
            onChangeLeague={() => setSetupOpen(true)}
          />
        </div>
      </header>

      <nav className="primary-nav" aria-label="Primary navigation">
        {views.map(([value, label]) => (
          <button
            key={value}
            className={view === value ? 'active' : ''}
            onClick={() => navigateTo(value)}
            type="button"
            aria-current={view === value ? 'page' : undefined}
          >
            {label}
          </button>
        ))}
      </nav>

      {view !== 'dashboard' ? (
        <div className="view-context">
          <span className="view-context-label">{view === 'defenses' ? 'Horizon' : 'Week'}</span>
          <fieldset className="week-switch">
            <legend className="sr-only">
              {view === 'defenses' ? 'Defense horizon' : 'Week window'}
            </legend>
            <button
              className={!advisorActive && week === 'this' ? 'active' : ''}
              aria-pressed={!advisorActive && week === 'this'}
              onClick={() => navigateTo(view, 'this')}
              type="button"
            >
              This week
            </button>
            <button
              className={!advisorActive && week === 'next' ? 'active' : ''}
              aria-pressed={!advisorActive && week === 'next'}
              onClick={() => navigateTo(view, 'next')}
              type="button"
            >
              Next week
            </button>
            {view === 'defenses' ? (
              <button
                className={advisorActive ? 'active' : ''}
                aria-pressed={advisorActive}
                onClick={() => navigateTo('defenses', week, 'playoffs')}
                type="button"
              >
                Playoff advisor
              </button>
            ) : null}
          </fieldset>
        </div>
      ) : null}

      {canceledLoadView === view ? (
        <div className="odds-canceled-note" role="status">
          {advisorActive
            ? 'Advisor refresh canceled. Existing results remain available.'
            : 'Odds refresh canceled. Existing results remain available.'}
          <button
            type="button"
            onClick={() => {
              setCanceledLoadView(null);
              setRefreshAttempt((value) => value + 1);
            }}
          >
            Retry
          </button>
        </div>
      ) : null}

      {view === 'dashboard' ? (
        <DashboardView
          lineup={dashboardLineup}
          defensesThisWeek={dashboardDefensesThis}
          defensesNextWeek={dashboardDefensesNext}
          loading={dashboardLoading}
          error={dashboardError}
          onOpenLineup={() => {
            setLineupTarget('mid');
            navigateTo('lineup', 'this');
          }}
          onOpenDefenses={(targetWeek) => navigateTo('defenses', targetWeek)}
          onCompareBenchPlayer={compareBenchPlayer}
        />
      ) : null}

      {view === 'players' ? (
        <main className={activeComparison ? 'workspace comparison-workspace' : 'workspace'}>
          {activeComparison
            ? [inspectorPane, analysisPane, rankingPane]
            : [rankingPane, analysisPane, inspectorPane]}
        </main>
      ) : null}

      {view === 'defenses' ? (
        advisorActive ? (
          <DefenseAdvisorView
            payload={advisorPayload}
            loading={advisorLoading}
            error={advisorError}
            identityReady={identityReady}
            onRefresh={() => {
              delete advisorRef.current[advisorKey];
              setCanceledLoadView(null);
              setAdvisorRefresh((value) => value + 1);
            }}
          />
        ) : (
          <DefenseView payload={defensePayload} loading={defenseLoading} error={defenseError} />
        )
      ) : null}

      {view === 'lineup' ? (
        <LineupView
          payload={lineupPayload}
          target={lineupTarget}
          loading={lineupLoading}
          error={lineupError}
          onTargetChange={setLineupTarget}
        />
      ) : null}

      {build?.image_tag === 'test' ? (
        <aside
          className="test-build-stamp"
          aria-label="Test build"
          title={`Commit ${build.commit} · Commit updated ${build.commit_at ?? 'unknown'} · Image built ${build.built_at ?? 'unknown'}`}
        >
          <strong>TEST</strong>
          <code>{build.commit_short}</code>
          <span>Updated {buildTimestamp(build.commit_at)}</span>
        </aside>
      ) : null}

      {oddsLoading && oddsDialogVisible && !setupOpen ? (
        <OddsLoadingDialog
          label={oddsLoading.label}
          completed={oddsLoading.completed}
          total={oddsLoading.total}
          advisor={advisorActive}
          onCancel={cancelOddsLoad}
        />
      ) : null}

      <LeagueSetup
        open={setupOpen}
        required={!identityReady}
        onClose={() => setSetupOpen(false)}
        onComplete={completeLeagueSetup}
      />
    </div>
  );
}
