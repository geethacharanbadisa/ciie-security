// Which teams go on to the next round (judging/who_goes_on.html). The list can show one category or one problem statement alone. A
// number ticks the best of the teams that are shown, or as many from each category, problem statement or group of judges, and leaves
// the ticks of the others. A tick changes the number. Two teams with the same marks, of which only one goes on, are named.
(function () {
  "use strict";
  var form = document.querySelector("[data-goes-on]"), file = document.querySelector("[data-goes-on-file]");
  if (!form) return;
  function all(what) { return Array.prototype.slice.call(form.querySelectorAll(what)); }
  var number = form.querySelector("[data-how-many]"), fromEach = form.querySelector("[data-from-each]");
  var boxes = all('[name="advance"]'), spreads = all("[data-spread]");
  var filters = all("[data-show]").map(function (select) {
    return { select: select, way: select.dataset.show, options: Array.prototype.slice.call(select.options) };
  });
  var compared = [];  // two teams are only compared when they are in the same part of these ways

  function isTicked(box) { return box.checked; }
  function isShown(box) { return !box.closest("li").hidden; }
  function goOn(some) { return some.filter(isTicked).length + " of " + some.length; }
  // Whether a team is in the part that a filter shows. An option that isn't about one part shows them all.
  function fits(box, filter) {
    var option = filter.select.options[filter.select.selectedIndex];
    return !option.hasAttribute("data-part") || option.dataset.part === box.dataset[filter.way];
  }
  function fittingAll(some) {
    return boxes.filter(function (box) { return some.every(function (filter) { return fits(box, filter); }); });
  }

  // Each filter offers only what is there with the filters before it, and says how many go on.
  function offer(filter, i) {
    var there = fittingAll(filters.slice(0, i)), chosen = filter.select.options[filter.select.selectedIndex];
    filter.select.textContent = "";
    filter.options.forEach(function (option) {
      var isPart = option.hasAttribute("data-part");
      var some = isPart ? there.filter(function (box) { return box.dataset[filter.way] === option.dataset.part; }) : there;
      if (isPart && !some.length) return;
      option.dataset.words = option.dataset.words || option.textContent;
      option.textContent = option.dataset.words + ": " + goOn(some);
      filter.select.appendChild(option);
    });
    filter.select.selectedIndex = Math.max(0, Array.prototype.indexOf.call(filter.select.options, chosen));
  }
  // From where the teams come that go on: from each part of the way that they are chosen by, or else of the first one that there is.
  function sayFromWhere() {
    var way = (fromEach && fromEach.value) || (spreads[0] && spreads[0].dataset.spread);
    var there = fittingAll(filters.filter(function (filter) { return filter.way !== way; }));
    spreads.forEach(function (spread) {
      spread.hidden = spread.dataset.spread !== way;
      if (!spread.hidden) spread.querySelectorAll("[data-part]").forEach(function (tag) {
        var some = there.filter(function (box) { return box.dataset[way] === tag.dataset.part; });
        tag.hidden = !some.length;
        tag.querySelector("[data-count]").textContent = goOn(some);
        tag.classList.toggle("tag-amber", !some.some(isTicked) && boxes.some(isTicked));
      });
    });
  }
  // The first two of these teams that have the same marks although only one of them goes on, in words.
  function twoAlike(some) {
    var pair = [];
    some.filter(isTicked).some(function (box) {
      var others = some.filter(function (other) {
        return !other.checked && box.dataset.marks && other.dataset.marks === box.dataset.marks
          && compared.every(function (way) { return other.dataset[way] === box.dataset[way]; });
      });
      if (others.length) pair = [box.dataset.name, others[0].dataset.name];
      return others.length;
    });
    return pair.length ? pair[0] + " and " + pair[1] + " have the same marks, but only " + pair[0] + " goes on." : "";
  }
  // typing: someone is writing in the box for the number, so that stays as it is.
  function say(typing) {
    filters.forEach(offer);
    boxes.forEach(function (box) { box.closest("li").hidden = !filters.every(function (filter) { return fits(box, filter); }); });
    var shown = boxes.filter(isShown);
    form.querySelector("[data-ticked]").textContent = boxes.filter(isTicked).length;
    form.querySelector("[data-of]").textContent = number.max = shown.length;
    if (!typing) number.value = shown.filter(isTicked).length;
    file.querySelector("[data-file-words]").textContent = shown.length < boxes.length ? "Excel file of these " + shown.length : "Excel file";
    form.querySelector("[data-same]").textContent = twoAlike(shown);
    sayFromWhere();
  }

  // The best n of the teams that are shown, or as many from each part as n allows. What doesn't divide goes to the best ones that are left.
  function best(n) {
    var shown = boxes.filter(isShown), way = fromEach && fromEach.value, chosen = [];
    if (way) {
      var many = {}, sorted = shown.filter(function (box) { return box.dataset[way] && box.dataset.marks; });
      sorted.forEach(function (box) { many[box.dataset[way]] = 0; });
      var each = Math.floor(n / Object.keys(many).length);
      chosen = sorted.filter(function (box) { return ++many[box.dataset[way]] <= each; });
    }
    shown.forEach(function (box) { if (chosen.length < n && chosen.indexOf(box) < 0) chosen.push(box); });
    return chosen;
  }
  function tickTheBest(typing) {
    var chosen = best(parseInt(number.value, 10) || 0);
    boxes.filter(isShown).forEach(function (box) { box.checked = chosen.indexOf(box) >= 0; });
    compared = filters.filter(function (filter) { return filter.select.selectedIndex > 0; }).map(function (filter) { return filter.way; });
    if (fromEach && fromEach.value) compared.push(fromEach.value);
    say(typing);
  }

  form.querySelector("[data-by-number]").hidden = false;
  number.addEventListener("input", function () { tickTheBest(true); });
  number.addEventListener("blur", function () { say(); });
  if (fromEach) fromEach.addEventListener("change", function () { tickTheBest(); });
  form.addEventListener("change", function (e) { if (e.target.name === "advance" || e.target.hasAttribute("data-show")) say(); });
  form.addEventListener("submit", function (e) {
    var n = boxes.filter(isTicked).length, alike = twoAlike(boxes);
    var says = n + " of " + boxes.length + " teams go on to " + form.dataset.next + ". Every team sees this right away." + (alike && "\n\n" + alike);
    if (n && !window.confirm(says)) e.preventDefault();
  });
  // The Excel file is about the teams that are shown, with the ticks as they are now, saved or not.
  file.addEventListener("submit", function () {
    var shown = boxes.filter(isShown), sent = { ticked: boxes.filter(isTicked), only: shown.length < boxes.length ? shown : [] };
    Object.keys(sent).forEach(function (name) {
      file.elements[name].disabled = false;
      file.elements[name].value = sent[name].map(function (box) { return box.value; }).join();
    });
  });
  window.addEventListener("pageshow", function () { say(); });  // the Back button brings back what was ticked and chosen
})();
