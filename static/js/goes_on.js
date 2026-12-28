// Which teams go on to the next round (judging/who_goes_on.html). A number ticks the best teams, and a tick changes the
// number. Where the judges worked in groups, a switch ticks as many from each group. Two teams with the same marks, of which
// only one goes on, are named.
(function () {
  "use strict";
  var form = document.querySelector("[data-goes-on]");
  if (!form) return;
  var number = form.querySelector("[data-how-many]"), same = form.querySelector("[data-same]"), count = form.querySelector("[data-ticked]");
  var boxes = Array.prototype.slice.call(form.querySelectorAll('[name="advance"]')), fromEach = form.querySelector("[data-from-each]");
  form.querySelector("[data-by-number]").hidden = false;
  if (fromEach) fromEach.closest("label").hidden = false;

  function ticked() { return boxes.filter(function (box) { return box.checked; }); }
  function byGroup() { return !!fromEach && fromEach.checked; }
  // The best n teams, or as many from each group as n allows. What doesn't divide goes to the best ones that are left.
  function best(n) {
    var chosen = [];
    if (byGroup()) {
      var many = {}, judged = boxes.filter(function (box) { return box.dataset.group; });
      judged.forEach(function (box) { many[box.dataset.group] = 0; });
      var each = Math.floor(n / Object.keys(many).length);
      chosen = judged.filter(function (box) { return ++many[box.dataset.group] <= each; });
    }
    boxes.forEach(function (box) { if (chosen.length < n && chosen.indexOf(box) < 0) chosen.push(box); });
    return chosen;
  }
  function tickTheBest() {
    var chosen = best(parseInt(number.value, 10) || 0);
    boxes.forEach(function (box) { box.checked = chosen.indexOf(box) >= 0; });
    compare();
  }
  function compare() {
    var inside = ticked();
    count.textContent = inside.length;
    var pair = [];
    inside.forEach(function (box) {
      boxes.forEach(function (other) {
        if (byGroup() && other.dataset.group !== box.dataset.group) return;
        if (!pair.length && !other.checked && box.dataset.marks && other.dataset.marks === box.dataset.marks) pair = [box.dataset.name, other.dataset.name];
      });
    });
    same.textContent = pair.length ? pair[0] + " and " + pair[1] + " have the same marks, but only " + pair[0] + " goes on." : "";
  }

  number.addEventListener("input", tickTheBest);
  if (fromEach) fromEach.addEventListener("change", tickTheBest);
  form.addEventListener("change", function (e) {
    if (e.target.name !== "advance") return;
    number.value = ticked().length;
    compare();
  });
  form.addEventListener("submit", function (e) {
    var n = ticked().length, says = n + " of " + boxes.length + " teams go on to " + form.dataset.next + ". Every team sees this right away.";
    if (same.textContent) says += "\n\n" + same.textContent;
    if (n && !window.confirm(says)) e.preventDefault();
  });
  compare();
})();
