const step = process.argv[2];

if (!new Set(["lint", "build", "test"]).has(step)) {
  throw new Error("Unknown fixture script: " + step);
}

console.log("ran " + step);
