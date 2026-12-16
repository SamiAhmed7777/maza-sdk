const assert = require('node:assert/strict');
const config = {available: false};
let method;
global.window = {
    wc: {
        wcSettings: {getSetting(key) { assert.equal(key, 'mazapay_data'); return config; }},
        wcBlocksRegistry: {registerPaymentMethod(value) {method = value;}}
    },
    wp: {element: {createElement: (...args) => args}}
};
require('../maza-pay/checkout.js');
assert.equal(method.name, 'mazapay');
assert.equal(method.canMakePayment(), false);
config.available = true;
assert.equal(method.canMakePayment(), true);
