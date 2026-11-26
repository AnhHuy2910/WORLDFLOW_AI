const $ = id => document.getElementById(id);
let game = null, journey = null, typed = '', busy = false, offset = 0;
let historyRows = [], playerProfile = null, messageKey = '';
let currentUsername = '';
function renderGreeting() { $('identity').textContent = currentUsername ? t('greeting', {username:currentUsername}) : ''; }
function showMessage(key) {
  messageKey = key;
  const el = $('message');
  el.textContent = key ? t(key) : '';
  if (key) { el.style.opacity = '0'; requestAnimationFrame(() => { el.style.opacity = '1'; }); }
}
function renderHistory() {
  $('history').replaceChildren();
  for (const row of historyRows) {
    const tr = document.createElement('tr');
    const date = new Date(row.started_at).toLocaleString(language === 'vi' ? 'vi-VN' : 'en-US');
    const time = document.createElement('time'); time.dateTime = row.started_at; time.textContent = date;
    const badge = document.createElement('span'); badge.className = 'history-status status-' + row.status; badge.textContent = t(row.status);
    for (const content of [time, badge, String(row.difficulty), `${row.guess_count}/6`]) {
      const cell = document.createElement('td');
      if (typeof content === 'string') cell.textContent = content; else cell.append(content);
      tr.append(cell);
    }
    const action = document.createElement('td');
    const button = document.createElement('button');
    button.className = 'secondary compact'; button.textContent = t('viewGame');
    button.setAttribute('aria-label', `${t('viewGame')}: ${date}, ${t(row.status)}`);
    button.onclick = () => work(async () => {
      game = await api('/games/' + row.id);
      if (game.journey_id === journey?.journey_id) adoptJourney(game);
      typed = ''; render(); $('board').focus();
    });
    action.append(button); tr.append(action); $('history').append(tr);
  }
  if (!historyRows.length) {
    const row = document.createElement('tr'), cell = document.createElement('td');
    cell.colSpan = 5; cell.className = 'history-empty'; cell.textContent = t('noHistory');
    row.append(cell); $('history').append(row);
  }
  $('profile').textContent = playerProfile ? t('profile', {count:playerProfile.games, rate:playerProfile.win_rate === null ? '—' : Math.round(playerProfile.win_rate * 100) + '%'}) : '';
}
// Retain retry IDs across network failures; credentials and tokens never enter storage.
const pending = new Map();
async function api(path, method = 'GET', body) {
  let response;
  try {
    response = await fetch('/api/v1' + path, {method, credentials: 'same-origin',
      headers: {'Content-Type': 'application/json'}, body: body === undefined ? undefined : JSON.stringify(body)});
  } catch { const error = new Error(); error.translationKey = 'networkError'; throw error; }
  if (response.status === 204) return null;
  const data = await response.json();
  if (!response.ok) { if (response.status === 401) signedOut(); const error = new Error(); error.translationKey = data.error?.code || 'requestFailed'; error.status = response.status; throw error; }
  return data;
}
async function work(action) {
  if (busy) return;
  busy = true; showMessage('');
  document.querySelectorAll('button,input').forEach(b => b.disabled = true);
  syncJourneyControls();
  try { await action(); } catch (error) { showMessage(error.translationKey || 'requestFailed'); }
  finally {
    busy = false;
    document.querySelectorAll('button,input').forEach(b => b.disabled = false);
    syncJourneyControls();
  }
}
function signedOut() { game = null; journey = null; typed = ''; currentUsername = ''; renderGreeting(); historyRows = []; playerProfile = null; pending.clear(); $('play').hidden = true; $('account').hidden = false; renderHistory(); render(); }
function signedIn(user) { currentUsername = user.username; renderGreeting(); $('research').checked = user.research_consent; $('play').hidden = false; $('account').hidden = true; $('password').value = ''; }
async function refreshHistory(append = false) {
  const data = await api('/me/history?offset=' + (append ? offset : 0));
  if (!append) { historyRows = []; offset = 0; }
  historyRows.push(...data.games);
  offset += data.games.length; $('more').hidden = data.games.length < 20;
  playerProfile = await api('/me/profile');
  renderHistory();
  return data.games;
}
function adoptJourney(response) {
  if (!response || !Object.prototype.hasOwnProperty.call(response, 'journey_id')) return;
  journey = {
    journey_id: response.journey_id,
    journey_status: response.journey_status,
    current_level: response.current_level,
    can_select_level: response.can_select_level === true,
    can_start_new_journey: response.can_start_new_journey === true,
    journey_completed: response.journey_completed === true,
    transition_reason: response.transition_reason
  };
}
async function reloadCurrentState() {
  adoptJourney(await api('/me/journey'));
  const rows = await refreshHistory();
  const active = rows.find(row => row.status === 'active');
  game = active ? await api('/games/' + active.id) : null;
  if (game?.journey_id === journey?.journey_id) adoptJourney(game);
  typed = '';
  render();
}
function render() {
  $('board').replaceChildren();
  const symbols = {green:'✓',yellow:'↔',gray:'×'};
  for (let r = 0; r < 6; r++) for (let c = 0; c < 5; c++) {
    const guess = game?.guesses[r], tile = document.createElement('div');
    const letter = guess?.word[c] || (r === game?.guesses.length && game?.status === 'active' ? typed[c] : '') || '';
    const color = guess?.feedback[c];
    tile.className = 'tile' + (color ? ' ' + color : '');
    tile.textContent = letter.toUpperCase();
    tile.setAttribute('aria-label', t('tile', {row:r+1, column:c+1, letter:letter || t('empty'), color:color ? t(color) : ''}));
    if (color) { const mark = document.createElement('small'); mark.textContent = symbols[color]; tile.append(mark); }
    $('board').append(tile);
  }
  $('game-info').textContent = game ? t('gameInfo', {level:game.difficulty, status:t(game.status), remaining:game.remaining}) + (game.solution ? t('answer', {word:game.solution.toUpperCase()}) : '') : t('emptyGame');
  $('abandon').hidden = game?.status !== 'active';
  renderJourney();
  syncJourneyControls();
  const hintPresentation = getHintPresentation(game);
  $('hint').hidden = !hintPresentation.available;
  $('hint').classList.remove('hint-mode-neutral', 'hint-mode-prominent_optional', 'hint-mode-subtle_optional');
  $('hint').classList.add(`hint-mode-${hintPresentation.mode}`);
  $('hint').classList.toggle('hint-promoted', hintPresentation.promoted);
  $('hint').classList.toggle('secondary', hintPresentation.secondary);
  $('hint-prompt').hidden = !hintPresentation.promptVisible;
  $('hint-prompt').textContent = t('hintOptionalPrompt');
  $('hint-picker').hidden = true;
  const savedHint = game?.hint;
  $('hint-result').hidden = !savedHint;
  $('hint-result').textContent = savedHint ? t('hintRevealed', {position:savedHint.position + 1, letter:savedHint.letter.toUpperCase()}) : '';
  renderKeyboard();
}
function renderJourney() {
  const currentLevel = journey?.current_level || (journey?.journey_id ? null : 1);
  const sameJourneyGame = Boolean(game && journey?.journey_id && game.journey_id === journey.journey_id);
  $('journey-progress').replaceChildren();
  for (let level = 1; level <= 5; level++) {
    const step = document.createElement('li');
    step.textContent = t('journeyLevelStep', {level});
    if (journey?.journey_status === 'completed') step.classList.add('is-complete');
    else if (level === currentLevel) {
      step.classList.add('is-current');
      step.setAttribute('aria-current', 'step');
    }
    $('journey-progress').append(step);
  }

  let statusKey = 'journeyReady';
  const values = {level: currentLevel || 1, gameLevel: game?.difficulty || currentLevel || 1};
  if (journey?.journey_status === 'completed') statusKey = 'journeyCompleted';
  else if (sameJourneyGame && historyRows[0]?.id === game.id && game.status === 'won'
      && journey?.transition_reason === 'win_progression') {
    statusKey = 'journeyAdvanced';
    values.completedLevel = game.difficulty;
    values.level = journey.current_level;
  } else if (sameJourneyGame && game.status === 'lost' && journey?.can_select_level) statusKey = 'journeyLost';
  else if (sameJourneyGame && game.status === 'abandoned' && journey?.can_select_level) statusKey = 'journeyAbandoned';
  else if (journey?.can_select_level) statusKey = 'journeyReselect';
  else if (journey?.journey_status === 'active') {
    statusKey = game?.status === 'active' && sameJourneyGame ? 'journeyActiveGame' : 'journeyCurrent';
  }
  $('journey-info').textContent = t(statusKey, values);
  $('new').querySelector('[data-i18n]').textContent = t(journey?.can_start_new_journey ? 'restartJourney' : 'newGame');

  const canSelect = journey?.can_select_level === true && game?.status !== 'active';
  const selector = $('level-selection');
  if (canSelect && selector.hidden) $('journey-level').value = String(journey.current_level || 1);
  selector.hidden = !canSelect;
}
function syncJourneyControls() {
  const activeGame = game?.status === 'active' || historyRows.some(row => row.status === 'active');
  $('new').disabled = busy || Boolean(activeGame);
  $('journey-level').disabled = busy || !journey?.can_select_level || Boolean(activeGame);
}
function renderKeyboard() {
  // Use only server feedback. A repeated gray letter cannot erase a known match.
  const priority = {gray:1, yellow:2, green:3}, letters = {};
  for (const guess of game?.guesses || []) {
    for (let i = 0; i < guess.word.length; i++) {
      const letter = guess.word[i].toUpperCase(), color = guess.feedback[i];
      if (priority[color] > (priority[letters[letter]] || 0)) letters[letter] = color;
    }
  }
  $('keyboard').querySelectorAll('[data-key]').forEach(button => {
    const color = letters[button.dataset.key];
    for (const status of Object.keys(priority)) button.classList.toggle(status, status === color);
    if (color) button.dataset.feedback = color;
    else delete button.dataset.feedback;
    button.setAttribute('aria-label', button.dataset.key + (color ? ': ' + t(color) : ''));
  });
}
function shakeCurrentRow() {
  if (!game) return;
  const rowIndex = game.guesses.length;
  const tiles = $('board').querySelectorAll('.tile');
  for (let c = 0; c < 5; c++) {
    const tile = tiles[rowIndex * 5 + c];
    if (tile) { tile.classList.remove('shake'); void tile.offsetWidth; tile.classList.add('shake'); }
  }
}
function popCurrentTile() {
  if (!game) return;
  const rowIndex = game.guesses.length;
  const colIndex = typed.length - 1;
  const tiles = $('board').querySelectorAll('.tile');
  const tile = tiles[rowIndex * 5 + colIndex];
  if (tile) { tile.classList.remove('pop'); void tile.offsetWidth; tile.classList.add('pop'); }
}
async function key(value) {
  if (busy || game?.status !== 'active' || !$('account').hidden) return;
  if (value === 'Backspace') typed = typed.slice(0, -1);
  else if (value === 'Enter') {
    if (typed.length !== 5) { showMessage('fiveLetters'); shakeCurrentRow(); return; }
    await work(async () => {
      const signature = `${game.id}:${typed}`;
      const requestId = pending.get(signature) || crypto.randomUUID(); pending.set(signature, requestId);
      try {
        game = await api(`/games/${game.id}/guesses`, 'POST', {word:typed, request_id:requestId});
        console.log('GAME AFTER GUESS:', game);
        console.log('GUESSES:', game?.guesses);
        console.log('TYPED BEFORE CLEAR:', typed);
        pending.delete(signature); adoptJourney(game); typed = ''; render(); await refreshHistory();
      } catch (err) {
        if (err.translationKey === 'word_not_allowed') shakeCurrentRow();
        if (err.translationKey === 'game_finished') {
          game = await api('/games/' + game.id);
          adoptJourney(game); typed = ''; render(); await refreshHistory();
        }
        throw err;
      }
    });
  } else if (/^[a-zA-Z]$/.test(value) && typed.length < 5) { typed += value.toLowerCase(); render(); popCurrentTile(); return; }
  render();
}
for (const keys of ['QWERTYUIOP','ASDFGHJKL','ZXCVBNM']) {
  const row = document.createElement('div');
  for (const k of keys) { const b = document.createElement('button'); b.dataset.key = k; b.textContent = k; b.onclick = () => { key(k); $('board').focus(); }; row.append(b); }
  $('keyboard').append(row);
}
const lastKeyboardRow = $('keyboard').lastElementChild;
for (const k of ['Enter','Backspace']) {
  const b = document.createElement('button'); b.className = 'key-action'; b.dataset.i18n = k; b.textContent = t(k);
  b.onclick = () => { key(k); $('board').focus(); };
  if (k === 'Enter') lastKeyboardRow.prepend(b); else lastKeyboardRow.append(b);
}
document.addEventListener('keydown', e => {
  if ($('how-to-play').open || $('delete-dialog').open) return;
  if (['INPUT','TEXTAREA','SELECT'].includes(e.target.tagName)) return;
  if (e.target.tagName === 'BUTTON' && e.key === 'Enter') return;
  if (e.key === 'Backspace' || e.key === 'Enter' || /^[a-zA-Z]$/.test(e.key)) { e.preventDefault(); key(e.key); }
});
$('auth').onsubmit = e => { e.preventDefault(); work(async () => {
  const mode = e.submitter?.value || 'login';
  const body = {username:$('username').value, password:$('password').value};
  if (mode === 'register') body.research_consent = $('consent').checked;
  signedIn(await api('/auth/' + mode,'POST',body));
  await reloadCurrentState();
}); };
$('new').onclick = () => work(async () => {
  const canSelect = journey?.can_select_level === true;
  const difficulty = canSelect ? Number($('journey-level').value) : null;
  const signature = `start:${journey?.journey_id || 'new'}:${difficulty ?? 'backend'}`;
  const id = pending.get(signature) || crypto.randomUUID(); pending.set(signature, id);
  const payload = {request_id:id};
  if (canSelect) payload.difficulty = difficulty;
  try {
    game = await api('/games','POST',payload);
    pending.delete(signature);
    adoptJourney(game);
    typed = ''; render(); $('board').focus(); await refreshHistory();
  } catch (error) {
    if (error.translationKey === 'active_game_exists') await reloadCurrentState();
    throw error;
  }
});
$('hint').onclick = () => { $('hint-picker').hidden = false; $('hint-position').focus(); };
$('hint-cancel').onclick = () => { $('hint-picker').hidden = true; };
$('hint-confirm').onclick = () => work(async () => {
  const position = Number($('hint-position').value);
  const signature = `${game.id}:hint:${position}`;
  const requestId = pending.get(signature) || crypto.randomUUID(); pending.set(signature, requestId);
  const result = await api(`/games/${game.id}/hints`, 'POST', {position, request_id:requestId});
  pending.delete(signature);
  game.hint = result; game.hint_used = true;
  $('hint-picker').hidden = true; render();
});
$('abandon').onclick = () => work(async () => {
  const gameId = game.id;
  try { game = await api(`/games/${gameId}/abandon`,'POST'); }
  catch (error) {
    if (error.translationKey === 'game_finished') game = await api(`/games/${gameId}`);
    else throw error;
  }
  adoptJourney(game); typed = ''; render(); await refreshHistory();
});
$('logout').onclick = () => work(async () => { await api('/auth/logout','POST'); signedOut(); });
$('research').onchange = () => work(async () => { try { signedIn(await api('/me/consent','POST',{research_consent:$('research').checked})); } catch (e) { $('research').checked = !$('research').checked; throw e; } });
$('more').onclick = () => work(() => refreshHistory(true));
$('download-data').onclick = () => work(async () => {
  const data = await api('/me/data');
  const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], {type:'application/json'}));
  const link = document.createElement('a'); link.href = url; link.download = 'wordflow-my-data.json';
  document.body.append(link); link.click(); link.remove(); setTimeout(() => URL.revokeObjectURL(url), 1000);
});
$('delete-account').onclick = () => { $('delete-password').value = ''; $('delete-dialog').showModal(); };
$('delete-cancel').onclick = () => { $('delete-dialog').close(); $('delete-password').value = ''; };
$('delete-form').onsubmit = event => { event.preventDefault(); work(async () => {
  const password = $('delete-password').value; $('delete-password').value = '';
  await api('/me/account', 'DELETE', {password}); $('delete-dialog').close(); signedOut();
}); };
$('help-button').onclick = () => $('how-to-play').showModal();
$('how-to-play').addEventListener('click', event => {
  if (event.target !== $('how-to-play')) return;
  const rect = event.target.getBoundingClientRect();
  if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) event.target.close();
});
document.addEventListener('languagechange', () => { renderGreeting(); render(); renderHistory(); showMessage(messageKey); });
render();
work(async () => { try { signedIn(await api('/auth/me')); } catch (e) { if (e.status === 401) return; throw e; }
  await reloadCurrentState();
});
