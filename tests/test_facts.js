// Run with: node --test tests/*.js
const assert = require("node:assert/strict");
const test = require("node:test");
const { FACTS, factsAbout, halvings, isHappy, primeFactors, roman } = require("../static/facts.js");

test("every number has something to say, short enough for the page", () => {
  assert.deepEqual(factsAbout(0), []);
  for (let n = 1; n <= 12000; n++) {
    const facts = factsAbout(n);
    assert.ok(facts.length, `nothing about ${n}`);
    for (const fact of facts) {
      assert.ok(fact.length <= 85, fact);
      assert.doesNotMatch(fact, /undefined|NaN/);
    }
  }
});

test("handpicked facts come first", () => {
  assert.equal(factsAbout(42)[0], FACTS[42]);
  assert.deepEqual(factsAbout(2100).slice(0, 2), FACTS[2100]);
});

test("the sums are right", () => {
  assert.deepEqual(primeFactors(2104), [2, 2, 2, 263]);
  assert.equal(roman(1994), "MCMXCIV");
  assert.equal(halvings(27), 111);
  assert.ok(isHappy(19) && !isHappy(4));
  assert.ok(factsAbout(2116).includes("2,116 is a perfect square! 46 × 46!"));
  assert.ok(factsAbout(2145).includes("1 to 65 all added up makes 2,145!"));
  assert.ok(factsAbout(2112).includes("2112 reads the same backwards!"));
  assert.ok(factsAbout(2111).includes("2,111 is prime, and so is 2,113!"));
  assert.ok(factsAbout(2160).includes("2,160 Minecraft days would take you 30 real days!"));
});
