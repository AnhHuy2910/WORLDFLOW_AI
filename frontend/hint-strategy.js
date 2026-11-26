const HINT_PRESENTATION_BY_CLUSTER = Object.freeze({
  0: Object.freeze({strategy: 'do_not_push_hint', mode: 'neutral'}),
  1: Object.freeze({strategy: 'proactive_optional_hint', mode: 'prominent_optional'}),
  2: Object.freeze({strategy: 'keep_hint_available', mode: 'subtle_optional'})
});

function getHintPresentation(game) {
  const available = game?.status === 'active' && game?.hint_used === false;
  // The policy is selected from stable_cluster; raw `cluster` can differ
  // between windows and must not override the strategy snapshot.
  const cluster = game?.decision?.stable_cluster;
  const contract = Number.isInteger(cluster) ? HINT_PRESENTATION_BY_CLUSTER[cluster] : null;
  const mode = contract && contract.strategy === game?.hint_strategy
    ? contract.mode
    : 'neutral';

  return {
    available,
    mode,
    promoted: available && mode === 'prominent_optional',
    promptVisible: available && mode === 'prominent_optional',
    secondary: mode !== 'prominent_optional'
  };
}

if (typeof module === 'object' && module.exports) module.exports = getHintPresentation;
