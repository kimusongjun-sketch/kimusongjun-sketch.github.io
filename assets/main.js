/* 가성비 팩트체크 · SmartPick — 공용 스크립트 (의존성 없음)
   1) 메인 페이지 카테고리 필터
   2) 본문 링크 복사 버튼
   3) 등록 글 수 표시
*/
(function () {
  'use strict';

  /* ---------------------------------------------
     1) 카테고리 필터 (index.html)
     카드의 data-category / data-category-label 을 읽어 칩을 만듭니다.
     --------------------------------------------- */
  var list = document.getElementById('post-list');
  var bar = document.getElementById('filter-bar');

  if (list && bar) {
    var cards = Array.prototype.slice.call(list.querySelectorAll('.post-card[data-category]'));

    // 등록 글 수 표시
    var countEl = document.getElementById('post-count');
    if (countEl) countEl.textContent = String(cards.length);

    if (cards.length > 0) {
      var cats = [];
      var seen = {};
      cards.forEach(function (card) {
        var slug = card.getAttribute('data-category') || 'all';
        if (!seen[slug]) {
          seen[slug] = 0;
          cats.push({ slug: slug, label: card.getAttribute('data-category-label') || slug });
        }
        seen[slug] += 1;
      });

      var chips = [{ slug: 'all', label: '전체', count: cards.length }];
      cats.forEach(function (c) { chips.push({ slug: c.slug, label: c.label, count: seen[c.slug] }); });

      function makeChip(item) {
        var btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'chip';
        btn.setAttribute('data-filter', item.slug);
        btn.setAttribute('aria-pressed', 'false');
        btn.appendChild(document.createTextNode(item.label));
        var cnt = document.createElement('span');
        cnt.className = 'count';
        cnt.textContent = String(item.count);
        btn.appendChild(cnt);
        return btn;
      }

      function applyFilter(slug) {
        cards.forEach(function (card) {
          var show = slug === 'all' || card.getAttribute('data-category') === slug;
          if (show) { card.removeAttribute('hidden'); } else { card.setAttribute('hidden', ''); }
        });
        Array.prototype.forEach.call(bar.querySelectorAll('.chip'), function (btn) {
          var active = btn.getAttribute('data-filter') === slug;
          btn.classList.toggle('is-active', active);
          btn.setAttribute('aria-pressed', active ? 'true' : 'false');
        });
      }

      bar.textContent = '';
      chips.forEach(function (item) { bar.appendChild(makeChip(item)); });
      bar.hidden = false;
      bar.addEventListener('click', function (ev) {
        var btn = ev.target.closest ? ev.target.closest('.chip') : null;
        if (!btn) return;
        applyFilter(btn.getAttribute('data-filter'));
      });

      // URL의 ?cat=tv 형태로 바로 필터된 목록을 열 수 있게 지원
      var params = new URLSearchParams(window.location.search);
      var initial = params.get('cat');
      applyFilter(initial && seen[initial] !== undefined ? initial : 'all');
    }
  }

  /* ---------------------------------------------
     2) 링크 복사 버튼 (posts/*.html)
     --------------------------------------------- */
  Array.prototype.forEach.call(document.querySelectorAll('[data-copy-link]'), function (btn) {
    var timer = null;
    btn.addEventListener('click', function () {
      var url = window.location.href.split('#')[0];
      function done(ok) {
        var prev = btn.getAttribute('data-label') || btn.textContent;
        btn.setAttribute('data-label', prev);
        btn.textContent = ok ? '복사됨 ✓' : '주소창의 URL을 복사해 주세요';
        if (timer) clearTimeout(timer);
        timer = setTimeout(function () { btn.textContent = prev; }, 1800);
      }
      if (navigator.clipboard && window.isSecureContext) {
        navigator.clipboard.writeText(url).then(function () { done(true); }, function () { done(false); });
      } else {
        try {
          var input = document.createElement('input');
          input.value = url;
          input.setAttribute('readonly', '');
          input.style.position = 'absolute';
          input.style.left = '-9999px';
          document.body.appendChild(input);
          input.select();
          var ok = document.execCommand('copy');
          document.body.removeChild(input);
          done(ok);
        } catch (e) { done(false); }
      }
    });
  });
})();
