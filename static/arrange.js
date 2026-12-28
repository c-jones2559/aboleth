"use strict";

// Holding an activity or a heading opens a small menu. Keep hold of an activity and move, and it
// comes along to be dropped somewhere else. Nodes that can be held have a `subject`:
// {group, item} for an activity or goal, {group, section} for a heading.

const HOLD = 450; // milliseconds
const main = document.getElementById("main");
const menu = document.getElementById("menu");
let held = null; // {node, subject, x, y, phase: "waiting" | "menu" | "dragging", ...}
let swallow = false; // the next click is the end of a hold, not a tap
let placing = null; // the activity waiting for a tap on where it should go

const isDragging = () => held?.phase === "dragging";

document.addEventListener("pointerdown", (event) => {
  swallow = false;
  if (!menu.hidden && !menu.contains(event.target)) {
    closeMenu();
    swallow = true; // the tap that closes the menu shouldn't also tick something
    return;
  }
  const node = event.target.closest?.(".item, .goal, .head h2, .head h3");
  if (held || !node?.subject || event.button !== 0 || !event.isPrimary) return;
  held = { node, subject: node.subject, x: event.clientX, y: event.clientY, phase: "waiting" };
  held.timer = setTimeout(lift, HOLD);
});

function lift() {
  if (!held?.node.isConnected) return letGo();
  held.phase = "menu";
  swallow = true;
  navigator.vibrate?.(10);
  openMenu(held.node, held.subject);
}

document.addEventListener("pointermove", (event) => {
  if (!held) return;
  const far = Math.hypot(event.clientX - held.x, event.clientY - held.y) > 10;
  if (held.phase === "waiting" && far) letGo(); // scrolling
  else if (held.phase === "menu" && far && held.subject.item) startDrag();
  if (isDragging()) dragTo(event.clientX, event.clientY);
});

// Without this the browser would start scrolling and take the touch away.
main.addEventListener("touchmove", (event) => {
  if (held && held.phase !== "waiting" && event.cancelable) event.preventDefault();
}, { passive: false });

document.addEventListener("pointerup", () => {
  if (isDragging()) drop();
  else letGo();
});
document.addEventListener("pointercancel", () => {
  const dragged = isDragging();
  letGo();
  if (dragged) renderGroups();
});

document.addEventListener("contextmenu", (event) => {
  const node = event.target.closest?.(".item, .goal, .head h2, .head h3");
  if (!node?.subject) return;
  event.preventDefault(); // Android's own long press, or a right click
  if (held?.phase === "waiting") {
    clearTimeout(held.timer);
    lift();
  } else if (!held) openMenu(node, node.subject);
});

document.addEventListener("click", (event) => {
  if (swallow) {
    swallow = false;
    event.stopPropagation();
    event.preventDefault();
    return;
  }
  const subject = placing && event.target.closest?.(".item, .goal, .head h2, .head h3")?.subject;
  if (!subject) return;
  event.stopPropagation();
  const moving = placing;
  if ((subject.group.key === GOALS) !== (moving.group.key === GOALS)) return;
  stopPlacing();
  if (subject.item === moving.item) return;
  const section = subject.item ? subject.item.section : subject.section;
  moveItem(moving, subject.group, section, subject.item?.name);
}, true);

document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape") return;
  closeMenu();
  if (placing) stopPlacing();
});

function letGo() {
  clearTimeout(held?.timer);
  held?.ghost?.remove();
  held?.node.classList.remove("lifted");
  document.querySelector(".into")?.classList.remove("into");
  held = null;
}

// ---------- the menu ----------

function openMenu(node, subject) {
  const { group, item, section } = subject;
  const choices = [];
  if (item) {
    choices.push(["Move", () => startPlacing(subject)]);
    choices.push(item.hidden ? ["Show", () => hide(subject, false)] : ["Hide", () => hide(subject, true)]);
    choices.push(["Edit", () => openEditor(group, item)]);
  } else {
    const by = (step) => () => editActivities({ op: "move_group", group: group.name, section, item: { by: step } });
    const fixed = !section && isList(group); // people and games stay in their own place
    if (!fixed) choices.push(["Move up", by(-1)], ["Move down", by(1)]);
    choices.push([fixed ? "Rename" : "Rename or put elsewhere", () => openGroupEditor(group, section)]);
  }
  menu.replaceChildren(...choices.map(([text, action]) => {
    const button = make("button", "", text);
    button.setAttribute("role", "menuitem");
    button.onclick = () => {
      closeMenu();
      action();
    };
    return button;
  }));
  menu.setAttribute("aria-label", item ? item.name : section || group.name);
  menu.hidden = false;
  const at = node.getBoundingClientRect();
  const size = menu.getBoundingClientRect();
  const left = at.left + (item ? at.width / 2 - size.width / 2 : 0);
  menu.style.left = `${Math.max(8, Math.min(left, innerWidth - size.width - 8))}px`;
  const above = at.top - size.height - 8;
  menu.style.top = `${above > 90 ? above : Math.min(at.bottom + 8, innerHeight - size.height - 8)}px`;
}

function closeMenu() {
  menu.hidden = true;
}
window.addEventListener("scroll", () => {
  if (!held) closeMenu();
}, { passive: true });

let undoTimer = 0;
async function hide({ group, item }, hidden) {
  const change = (value) => ({ op: "hide", group: group.name, label: item.name, item: { hidden: value } });
  $("undo").hidden = true;
  if (!await editActivities(change(hidden)) || !hidden) return;
  $("undo").firstElementChild.textContent = isTicked(group, item)
    ? `${item.name} is hidden, but stays here today because it's ticked.` : `${item.name} is hidden.`;
  $("undo").lastElementChild.onclick = () => hide({ group, item }, false);
  $("undo").hidden = false;
  clearTimeout(undoTimer);
  undoTimer = setTimeout(() => { $("undo").hidden = true; }, 8000);
}

// ---------- moving by tapping, for long distances and for anyone who can't drag ----------

function startPlacing(subject) {
  placing = subject;
  $("placing").firstElementChild.textContent =
    `Tap what ${subject.item.name} should go before, or a group's name to put it at the end.`;
  $("placing").hidden = false;
}

function stopPlacing() {
  placing = null;
  $("placing").hidden = true;
}
document.getElementById("placing").lastElementChild.onclick = stopPlacing;

async function moveItem({ group, item }, target, section, before) {
  if (target === group && section === item.section && isKind(group, "games")) {
    setStatus("Games are sorted by when you played them.");
    return false;
  }
  return editActivities({
    op: "move", group: group.name, label: item.name,
    item: { group: target.name, section, before: before || "" },
  });
}

// ---------- dragging ----------

function startDrag() {
  closeMenu();
  const { node } = held;
  const at = node.getBoundingClientRect();
  const ghost = node.cloneNode(true);
  ghost.classList.add("ghost");
  ghost.style.width = `${at.width}px`;
  ghost.style.left = `${at.left}px`;
  ghost.style.top = `${at.top}px`;
  document.body.append(ghost);
  node.classList.add("lifted");
  Object.assign(held, { phase: "dragging", ghost, parent: node.parentNode, next: node.nextSibling, into: null });
  requestAnimationFrame(scrollAtEdges);
}

function dragTo(x, y) {
  Object.assign(held, { atX: x, atY: y });
  const { node, ghost } = held;
  ghost.style.transform = `translate(${x - held.x}px, ${y - held.y}px) scale(1.1)`;
  document.querySelector(".into")?.classList.remove("into");
  held.into = null;
  const under = document.elementFromPoint(x, y);
  const isGoal = held.subject.group.key === GOALS;
  const over = under?.closest(".item, .goal");
  if (over) {
    if (over === node || !over.subject?.item.aliases || (over.subject.group.key === GOALS) !== isGoal) return;
    const at = over.getBoundingClientRect();
    const after = isGoal ? y > at.top + at.height / 2 : x > at.left + at.width / 2;
    const spot = after ? over.nextSibling : over;
    if (spot !== node) over.parentNode.insertBefore(node, spot);
    return;
  }
  const box = under?.closest(".region");
  if (!box || (box.region.group.key === GOALS) !== isGoal) return;
  const list = box.querySelector(":scope > .list");
  if (!list) {
    held.into = box.region; // folded away, so it goes at the end
    box.classList.add("into");
  } else if (under.closest(".head") || !list.querySelector(".item:not(.lifted), .goal:not(.lifted)")) list.append(node);
}

function scrollAtEdges() {
  if (!isDragging()) return;
  const { atX, atY } = held;
  const [top, bottom] = [130, innerHeight - 90];
  const speed = atY < top ? (atY - top) / 6 : atY > bottom ? (atY - bottom) / 6 : 0;
  if (speed) {
    window.scrollBy(0, speed);
    dragTo(atX, atY);
  }
  requestAnimationFrame(scrollAtEdges);
}

function drop() {
  const { node, subject, into, parent, next } = held;
  const region = into || node.closest(".region").region;
  const stayed = !into && node.parentNode === parent && node.nextSibling === next;
  const follower = into ? null : node.nextElementSibling;
  letGo();
  if (stayed) return renderGroups();
  moveItem(subject, region.group, region.section, follower?.subject.item.aliases && follower.subject.item.name)
    .then((moved) => moved || renderGroups());
}
