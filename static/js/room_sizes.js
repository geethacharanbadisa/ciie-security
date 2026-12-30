// How many teams fit in each room of an event (teams/room_sizes.html). The line at the bottom adds up the boxes while somebody types, and
// one number can go into many boxes at once. A box is red while more teams are in its room than fit there.
(function () {
  "use strict";
  var form = document.querySelector("[data-room-sizes]"), tool = document.querySelector("[data-same]");
  if (!form) return;
  var says = form.querySelector("[data-says]"), teams = Number(form.dataset.teams), same = tool.querySelector("input");
  var boxes = Array.prototype.slice.call(form.querySelectorAll(".room-size input")), onlyEmpty = tool.querySelector('[data-put="empty"]');

  function isEmpty(box) { return box.value.trim() === ""; }
  function counted(n, what) { return n + " " + what + (n === 1 ? "" : "s"); }

  // The same words as teams.selectors.Space says.
  function inWords(places, empty) {
    var fit = "Places for " + counted(places, "team");
    if (empty === boxes.length) return "No room has a limit yet.";
    if (empty) return fit + ", and " + counted(empty, "room") + " without a limit.";
    if (teams > places) return fit + ": " + (teams - places) + " too few for " + counted(teams, "team") + ".";
    return fit + (teams ? ", and " + counted(teams, "team") + (teams === 1 ? " needs" : " need") + " one." : ".");
  }
  function count() {
    var places = 0, empty = boxes.filter(isEmpty).length;
    boxes.forEach(function (box) {
      places += Number(box.value) || 0;
      box.closest(".room-size").classList.toggle("is-over", !isEmpty(box) && Number(box.dataset.taken) > Number(box.value));
    });
    says.textContent = inWords(places, empty);
    onlyEmpty.hidden = !empty || empty === boxes.length;
  }

  function put(some) {
    if (isEmpty(same)) return same.focus();
    some.forEach(function (box) { box.value = same.value; });
    count();
  }
  tool.hidden = false;
  tool.addEventListener("click", function (e) {
    var button = e.target.closest("[data-put]");
    if (button) put(button === onlyEmpty ? boxes.filter(isEmpty) : boxes);
  });
  same.addEventListener("keydown", function (e) { if (e.key === "Enter") put(boxes); });
  form.addEventListener("input", count);
  window.addEventListener("pageshow", count);  // the Back button brings back what was typed
})();
