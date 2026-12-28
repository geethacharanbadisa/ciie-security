// Who is in a classroom: attendance/take.html. One box ticks everyone, and the bar at the bottom counts the ticks that aren't saved yet.
(function () {
  "use strict";
  var form = document.querySelector("[data-ticks]"), all = form && form.querySelector("[data-tick-all]");
  if (!all) return;
  var says = form.querySelector("[data-ticked]"), saved = says.textContent;
  var boxes = Array.prototype.slice.call(form.querySelectorAll('[name="here"]'));

  function count() {
    var n = boxes.filter(function (box) { return box.checked; }).length;
    var changed = boxes.some(function (box) { return box.checked !== box.defaultChecked; });
    all.checked = n === boxes.length;
    all.indeterminate = n > 0 && n < boxes.length;
    says.textContent = changed ? n + " of " + boxes.length + " ticked, not saved yet" : saved;
  }

  all.parentElement.hidden = false;
  form.addEventListener("change", function (e) {
    if (e.target === all) boxes.forEach(function (box) { box.checked = all.checked; });
    count();
  });
  window.addEventListener("pageshow", count);  // the Back button brings back the ticks
})();
