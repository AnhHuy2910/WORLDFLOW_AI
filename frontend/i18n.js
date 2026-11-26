const translations = {
  en: {
    historyDate:'Date and time', historyStatus:'Result', historyLevel:'Level', historyGuesses:'Guesses', historyAction:'Details', viewGame:'View', noHistory:'No games yet. Start your first game!',
    helpTitle:'How to play', helpClose:'Close', helpIntro:'Find the five-letter English word in up to six guesses.',
    helpInput:'Type a dictionary word. Press Enter to submit and Backspace to delete. Invalid words do not consume a guess.',
    helpColors:'Use the tile and keyboard feedback to choose your next guess.',
    helpRepeated:'Repeated letters are limited by their count in the answer. Correct positions are matched first; keyboard colors keep green before yellow before gray.',
    helpHistory:'Resume a saved game from your history. To start another game, finish or abandon your active game first. Signing out keeps your history.',
    welcome:'Find your flow', intro:'Sign in to keep your games across visits and devices.',
    greeting:'Hello, {username}', username:'Username', password:'Password · at least 12 characters', consent:'Optional: allow future research use of my gameplay logs.',
    privacy:'Playing saves operational history. Research is optional: consent permits pseudonymous gameplay exports from that point onward. Withdrawal blocks future exports. No model has been trained. See README for your data export and deletion options.',
    login:'Sign in', register:'Create account', logout:'Sign out', next:'Your next word', newGame:'New game', abandon:'Abandon game',
    emptyGame:'Start a new game or resume one from your history.', absentLegend:'not in the answer',
    hint:'Hint (free)', hintPrompt:'Need a hint?', hintOptionalPrompt:'A hint is available if you would like one.', hintChoose:'Choose which position to reveal (1–5)', hintConfirm:'Reveal letter', hintRevealed:'Hint: position {position} is {letter}.', hint_already_used:'You have already used this game’s hint.', hint_idempotency_conflict:'Request ID already used for a different hint.',
    baseline:'Your Journey advances through five levels. Use one free hint per game to reveal a letter.', research:'Allow research use of gameplay logs',
    history:'Your history', more:'Load older games', footerDescription:'English word guessing game', footerCopyright:'© 2026 WordFlow AI',
    board:'Wordle board: six rows of five letters', keyboard:'On-screen keyboard', Enter:'Enter', Backspace:'Delete',
    active:'In progress', won:'Won', lost:'Lost', abandoned:'Abandoned', green:'correct position', yellow:'wrong position', gray:'absent', empty:'empty',
    tile:'Row {row}, column {column}: {letter} {color}', gameInfo:'Level {level} · {status} · {remaining} guesses left', answer:' · Answer: {word}',
    historyRow:'{date} · {status} · level {level} · {count}/6', profile:'{count} games · win rate {rate} (won/lost games)', fiveLetters:'Enter five letters.',
    requestFailed:'Request failed. Please try again.', networkError:'Cannot connect to the server. Please check your connection.',
    unauthorized:'Please sign in again; your session may have expired or been revoked.', registration_conflict:'Username unavailable',
    invalid_credentials:'Invalid username or password', rate_limited:'Too many authentication attempts; wait one minute',
    game_not_found:'Game not found', active_game_exists:'Resume or abandon your active game first',
    dictionary_unavailable:'Game dictionary is unavailable. Please try again later.', idempotency_conflict:'Request ID already used for a different guess',
    game_finished:'This game has ended', word_not_allowed:'Word is not in the dictionary', guess_limit:'No guesses remaining',
    validation_error:'Invalid request fields. Check your username, password or five-letter guess.', invalid_pagination:'Invalid history page',
    conflict:'Conflicting write; reload and retry', database_unavailable:'Database temporarily unavailable', internal_error:'Unexpected server error',
    origin_denied:'This website address is not permitted. Open the configured project URL.'
  },
  vi: {
    historyDate:'Ngày giờ', historyStatus:'Kết quả', historyLevel:'Mức khó', historyGuesses:'Lượt đoán', historyAction:'Chi tiết', viewGame:'Xem', noHistory:'Chưa có lịch sử. Hãy bắt đầu ván đầu tiên!',
    helpTitle:'Hướng dẫn chơi', helpClose:'Đóng', helpIntro:'Tìm từ tiếng Anh gồm năm chữ cái trong tối đa sáu lượt đoán.',
    helpInput:'Nhập một từ trong từ điển. Nhấn Enter/Gửi để đoán, Backspace/Xóa để xóa chữ. Từ không hợp lệ không làm mất lượt.',
    helpColors:'Dựa vào phản hồi trên ô chữ và bàn phím để chọn từ đoán tiếp theo.',
    helpRepeated:'Chữ lặp chỉ được tính theo số lần có trong đáp án. Ưu tiên ghép đúng vị trí trước; màu phím giữ xanh trước vàng, vàng trước xám.',
    helpHistory:'Mở ván đã lưu từ lịch sử để tiếp tục. Muốn tạo ván mới, hãy hoàn thành hoặc bỏ ván đang chơi trước. Đăng xuất không làm mất lịch sử.',
    welcome:'Tìm nhịp chơi của bạn', intro:'Đăng nhập để giữ lịch sử chơi qua nhiều lần truy cập và thiết bị.',
    greeting:'Chào, {username}', username:'Tên đăng nhập', password:'Mật khẩu · ít nhất 12 ký tự', consent:'Tùy chọn: cho phép sử dụng lịch sử chơi cho nghiên cứu sau này.',
    privacy:'Lịch sử được lưu để vận hành trò chơi. Nghiên cứu là tùy chọn: đồng ý cho phép xuất lịch sử từ thời điểm đó dưới mã tài khoản. Rút lại sẽ chặn các lần xuất tiếp theo. Chưa huấn luyện mô hình. Xem README để tải hoặc xóa dữ liệu của bạn.',
    login:'Đăng nhập', register:'Tạo tài khoản', logout:'Đăng xuất', next:'Từ tiếp theo của bạn', newGame:'Ván mới', abandon:'Bỏ ván',
    emptyGame:'Bắt đầu ván mới hoặc tiếp tục một ván trong lịch sử.', absentLegend:'không có trong đáp án',
    hint:'Gợi ý (miễn phí)', hintPrompt:'Bạn cần gợi ý không?', hintOptionalPrompt:'Bạn có thể dùng gợi ý nếu muốn.', hintChoose:'Chọn vị trí chữ cần tiết lộ (1–5)', hintConfirm:'Tiết lộ chữ cái', hintRevealed:'Gợi ý: vị trí {position} là chữ {letter}.', hint_already_used:'Bạn đã sử dụng gợi ý trong ván này.', hint_idempotency_conflict:'Mã yêu cầu đã được dùng cho gợi ý khác.',
    baseline:'Hành trình của bạn tiến qua năm mức. Mỗi ván có một gợi ý miễn phí để tiết lộ một chữ cái.', research:'Cho phép sử dụng lịch sử chơi cho nghiên cứu',
    history:'Lịch sử của bạn', more:'Xem các ván trước', footerDescription:'Trò chơi đoán từ tiếng Anh', footerCopyright:'© 2026 WordFlow AI',
    board:'Bảng Wordle: sáu hàng, mỗi hàng năm chữ cái', keyboard:'Bàn phím trên màn hình', Enter:'Gửi', Backspace:'Xóa',
    active:'Đang chơi', won:'Thắng', lost:'Thua', abandoned:'Đã bỏ ván', green:'đúng vị trí', yellow:'sai vị trí', gray:'không có', empty:'trống',
    tile:'Hàng {row}, cột {column}: {letter} {color}', gameInfo:'Mức {level} · {status} · còn {remaining} lượt đoán', answer:' · Đáp án: {word}',
    historyRow:'{date} · {status} · mức {level} · {count}/6', profile:'{count} ván · tỷ lệ thắng {rate} (trên các ván thắng/thua)', fiveLetters:'Hãy nhập đủ năm chữ cái.',
    requestFailed:'Yêu cầu không thành công. Vui lòng thử lại.', networkError:'Không thể kết nối máy chủ. Vui lòng kiểm tra kết nối.',
    unauthorized:'Vui lòng đăng nhập lại; phiên có thể đã hết hạn hoặc bị thu hồi.', registration_conflict:'Tên đăng nhập đã được sử dụng',
    invalid_credentials:'Tên đăng nhập hoặc mật khẩu không đúng', rate_limited:'Quá nhiều lần xác thực; vui lòng chờ một phút',
    game_not_found:'Không tìm thấy ván chơi', active_game_exists:'Hãy tiếp tục hoặc bỏ ván đang chơi trước',
    dictionary_unavailable:'Từ điển trò chơi chưa sẵn sàng. Vui lòng thử lại sau.', idempotency_conflict:'Mã yêu cầu đã được dùng cho một từ đoán khác',
    game_finished:'Ván chơi đã kết thúc', word_not_allowed:'Từ này không có trong từ điển', guess_limit:'Đã hết lượt đoán',
    validation_error:'Dữ liệu chưa hợp lệ. Kiểm tra tên đăng nhập, mật khẩu hoặc từ đoán gồm năm chữ cái.', invalid_pagination:'Trang lịch sử không hợp lệ',
    conflict:'Thao tác bị xung đột; hãy tải lại và thử lại', database_unavailable:'Cơ sở dữ liệu tạm thời không khả dụng', internal_error:'Máy chủ gặp lỗi ngoài dự kiến',
    origin_denied:'Địa chỉ trang web chưa được cho phép. Hãy mở đúng URL đã cấu hình.'
  }
};
Object.assign(translations.en, {
  dataOptions:'Your data', downloadData:'Download my data', deleteAccount:'Delete my account',
  dataPolicy:'Download your account history or permanently delete your account. Research snapshots already exported require a separate removal request to the study operator.',
  deleteWarning:'This permanently deletes your account and gameplay history. Enter your password to confirm.'
});
Object.assign(translations.vi, {
  dataOptions:'Dữ liệu của bạn', downloadData:'Tải dữ liệu của tôi', deleteAccount:'Xóa tài khoản của tôi',
  dataPolicy:'Tải lịch sử hoặc xóa vĩnh viễn tài khoản. Nếu dữ liệu đã được xuất vào snapshot nghiên cứu, cần yêu cầu người phụ trách nghiên cứu xử lý riêng bản đã xuất.',
  deleteWarning:'Thao tác này xóa vĩnh viễn tài khoản và lịch sử chơi. Nhập mật khẩu để xác nhận.'
});
Object.assign(translations.en, {
  journeyHeading:'Your Journey', journeyProgressLabel:'Journey progress',
  journeyLevelStep:'Level {level}', journeyLevelLabel:'Level', chooseJourneyLevel:'Choose your next level',
  restartJourney:'Start new Journey', journeyReady:'Your Journey starts at Level 1.',
  journeyCurrent:'Current Journey level: {level} of 5.',
  journeyActiveGame:'Journey level {level} of 5. This game is Level {gameLevel}.',
  journeyAdvanced:'You won Level {completedLevel}. Your next game will be Level {level}.',
  journeyLost:'You lost at Level {gameLevel}. Choose a level from 1 to 5 to continue.',
  journeyAbandoned:'Game abandoned at Level {gameLevel}. Choose a level from 1 to 5 to continue.',
  journeyReselect:'Journey level {level} of 5. Choose a level from 1 to 5 for your next game.',
  journeyCompleted:'Journey completed. Start a new Journey at Level 1.',
  dictionary_unavailable:'No words are available for this difficulty. Choose another level or try again later.'
});
Object.assign(translations.vi, {
  journeyHeading:'H\u00e0nh tr\u00ecnh c\u1ee7a b\u1ea1n', journeyProgressLabel:'Ti\u1ebfn tr\u00ecnh h\u00e0nh tr\u00ecnh',
  journeyLevelStep:'M\u1ee9c {level}', journeyLevelLabel:'M\u1ee9c', chooseJourneyLevel:'Ch\u1ecdn m\u1ee9c ti\u1ebfp theo',
  restartJourney:'B\u1eaft \u0111\u1ea7u h\u00e0nh tr\u00ecnh m\u1edbi', journeyReady:'H\u00e0nh tr\u00ecnh c\u1ee7a b\u1ea1n b\u1eaft \u0111\u1ea7u t\u1eeb M\u1ee9c 1.',
  journeyCurrent:'M\u1ee9c hi\u1ec7n t\u1ea1i c\u1ee7a h\u00e0nh tr\u00ecnh: {level}/5.',
  journeyActiveGame:'H\u00e0nh tr\u00ecnh \u1edf M\u1ee9c {level}/5. V\u00e1n n\u00e0y \u1edf M\u1ee9c {gameLevel}.',
  journeyAdvanced:'B\u1ea1n \u0111\u00e3 th\u1eafng M\u1ee9c {completedLevel}. V\u00e1n ti\u1ebfp theo s\u1ebd l\u00e0 M\u1ee9c {level}.',
  journeyLost:'B\u1ea1n thua \u1edf M\u1ee9c {gameLevel}. H\u00e3y ch\u1ecdn M\u1ee9c 1\u20135 cho v\u00e1n ti\u1ebfp theo.',
  journeyAbandoned:'B\u1ea1n \u0111\u00e3 b\u1ecf v\u00e1n \u1edf M\u1ee9c {gameLevel}. H\u00e3y ch\u1ecdn M\u1ee9c 1\u20135 cho v\u00e1n ti\u1ebfp theo.',
  journeyReselect:'H\u00e0nh tr\u00ecnh \u1edf M\u1ee9c {level}/5. H\u00e3y ch\u1ecdn M\u1ee9c 1\u20135 cho v\u00e1n ti\u1ebfp theo.',
  journeyCompleted:'H\u00e0nh tr\u00ecnh \u0111\u00e3 ho\u00e0n th\u00e0nh. B\u1eaft \u0111\u1ea7u h\u00e0nh tr\u00ecnh m\u1edbi t\u1eeb M\u1ee9c 1.',
  dictionary_unavailable:'Ch\u01b0a c\u00f3 t\u1eeb ph\u00f9 h\u1ee3p v\u1edbi m\u1ee9c \u0111\u1ed9 kh\u00f3 n\u00e0y. H\u00e3y ch\u1ecdn m\u1ee9c kh\u00e1c ho\u1eb7c th\u1eed l\u1ea1i sau.'
});
let language = 'en';
try { const saved = localStorage.getItem('wordflow_language'); if (saved === 'vi' || saved === 'en') language = saved; } catch { /* Storage can be disabled. */ }
function t(key, values = {}) {
  return (translations[language][key] || translations.en[key] || translations[language].requestFailed)
    .replace(/\{(\w+)\}/g, (_, name) => String(values[name] ?? ''));
}
function applyLanguage() {
  document.documentElement.lang = language;
  document.querySelectorAll('[data-i18n]').forEach(el => { el.textContent = t(el.dataset.i18n); });
  document.querySelectorAll('[data-i18n-aria]').forEach(el => { el.setAttribute('aria-label', t(el.dataset.i18nAria)); });
  document.getElementById('language-select').value = language;
}
document.getElementById('language-select').onchange = event => {
    language = event.target.value;
    try { localStorage.setItem('wordflow_language', language); } catch { /* Keep the selection for this page. */ }
    applyLanguage();
    document.dispatchEvent(new Event('languagechange'));
};
applyLanguage();
