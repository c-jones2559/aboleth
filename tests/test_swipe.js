"use strict";
const test = require("node:test");
const assert = require("node:assert");
const { turns } = require("../static/swipe.js");

test("a long swipe turns the page, however slow", () => {
  assert.equal(turns(-120, 0, 360), true);
  assert.equal(turns(120, 0, 360), true);
});
test("a short one only does when it's quick", () => {
  assert.equal(turns(-50, 0, 360), false);
  assert.equal(turns(-50, -0.8, 360), true);
  assert.equal(turns(-15, -0.8, 360), false);
});
test("going back before letting go cancels it", () => {
  assert.equal(turns(-150, 0.5, 360), false);
});
