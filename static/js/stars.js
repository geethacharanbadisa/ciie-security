// The stars of a mark sheet (judging/_stars.html). Each star carries the marks that the website works out for it: picking one shows
// them next to the stars and adds up the total. Where the event has bands (#bands), their names show too: that of the total once every
// line has marks. Where the stars have words, those of the picked one stand out, and a switch leaves only these: who has marked a few
// teams knows the others.
(function () {
  "use strict";
  var form = document.querySelector("form[data-marks]");
  if (!form) return;
  var total = form.querySelector("[data-marks-total]"), totalBand = form.querySelector("[data-total-band]");
  var named = document.getElementById("bands"), bands = named ? JSON.parse(named.textContent) : [];

  function band(marks, most) {
    if (!bands.length || isNaN(marks) || !most) return "";
    var reached = bands.filter(function (each) { return marks * 100 / most >= each.min; });
    return (reached[0] || bands[bands.length - 1]).name;
  }
  function marksIn(row) {
    var picked = row.querySelector(".star-input:checked"), shown = row.querySelector("[data-star-marks]");
    if (picked) shown.textContent = picked.getAttribute("data-marks");
    row.querySelectorAll("[data-star]").forEach(function (words) {
      words.parentNode.classList.toggle("is-picked", !!picked && words.getAttribute("data-star") === picked.value);
    });
    return parseFloat(picked ? picked.getAttribute("data-marks") : shown.getAttribute("data-typed"));
  }
  function addUp() {
    var hundredths = 0, most = 0, isWhole = true;
    form.querySelectorAll(".mark-field").forEach(function (row) {
      var marks = marksIn(row), outOf = parseFloat(row.getAttribute("data-max"));
      row.querySelector("[data-band]").textContent = band(marks, outOf);
      most += outOf;
      if (isNaN(marks)) isWhole = false;
      else hundredths += Math.round(marks * 100);
    });
    if (total) total.textContent = hundredths / 100;
    if (totalBand) totalBand.textContent = isWhole ? band(hundredths / 100, most) : "";
  }
  form.addEventListener("change", addUp);
  addUp();

  var all = form.querySelector("[data-words]"), KEPT = "every-star";  // on this phone, for the next teams too
  if (!all) return;
  function show() { form.classList.toggle("is-short", !all.checked); }
  try { all.checked = localStorage.getItem(KEPT) !== "no"; } catch (e) { /* it shows them again next time */ }
  all.parentNode.hidden = false;
  all.addEventListener("change", function (e) {
    e.stopPropagation();  // nothing about the marks has changed
    try { localStorage.setItem(KEPT, all.checked ? "yes" : "no"); } catch (e2) { /* as above */ }
    show();
  });
  show();
})();
