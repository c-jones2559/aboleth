// Run with: node --test tests/*.js
const assert = require("node:assert/strict");
const test = require("node:test");
const { FACTS, factAbout, halvings, isHappy, primeFactors, roman } = require("../static/facts.js");

test("every number has a fact, short enough for the page", () => {
  assert.equal(factAbout(0), "");
  for (let n = 1; n <= 12000; n++) {
    assert.ok(factAbout(n), `nothing about ${n}`);
    assert.ok(factAbout(n).length <= 85, factAbout(n));
    assert.doesNotMatch(factAbout(n), /undefined|NaN/);
  }
});

test("a fact about this number alone beats one that fits any number", () => {
  assert.equal(factAbout(42), FACTS[42]);
  assert.equal(factAbout(2809), "2,809 is a perfect square! 53 × 53!");
  assert.equal(factAbout(2701), "1 to 73 all added up makes 2,701!");
  assert.equal(factAbout(2662), "2662 reads the same backwards!");
  assert.equal(factAbout(2729), "2,729 is prime, and so is 2,731!");
  assert.equal(factAbout(2871), "2,871 Minecraft days would take you 40 real days!");
});

test("the sums are right", () => {
  assert.deepEqual(primeFactors(2104), [2, 2, 2, 263]);
  assert.equal(roman(1994), "MCMXCIV");
  assert.equal(halvings(27), 111);
  assert.ok(isHappy(19) && !isHappy(4));
});
