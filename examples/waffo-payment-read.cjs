// Optional receiver-side example. Install the official @waffo/pancake-ts SDK.
const fs = require('node:fs');
const crypto = require('node:crypto');

const QUERY = 'query($id:String!){payment(id:$id){id orderId status refundStatus orderMerchantExternalId periodNumber snapshotAmountDetails{total currency}}}';

async function paymentStatus(client, paymentId) {
  if (typeof paymentId !== 'string' || !/^PAY_[A-Za-z0-9]+$/.test(paymentId)) {
    throw new Error('Exact saved Waffo payment ID required');
  }
  const result = await client.graphql.query({query: QUERY, variables: {id: paymentId}});
  if (result.errors?.length) throw new Error('Provider query unavailable');
  const payment = (result.data ?? result).payment;
  if (!payment || payment.id !== paymentId) throw new Error('Exact payment not found');
  return payment;
}

function privateKeyFromFile(path) {
  const fd = fs.openSync(path, fs.constants.O_RDONLY | fs.constants.O_NOFOLLOW | fs.constants.O_NONBLOCK);
  try {
    const info = fs.fstatSync(fd);
    if (!info.isFile() || (info.mode & 0o077) !== 0 || info.size > 8192) {
      throw new Error('Use a private key file with mode 0600');
    }
    const raw = fs.readFileSync(fd, 'utf8').trim();
    return crypto.createPrivateKey(raw.startsWith('-----') ? raw
      : {key: Buffer.from(raw,'base64'), type:'pkcs8', format:'der'})
      .export({type:'pkcs8',format:'pem'}).toString();
  } finally {
    fs.closeSync(fd);
  }
}

function connect(merchantId, keyFile, environment) {
  if (!merchantId || !['test','prod'].includes(environment)) {
    throw new Error('Choose correct Waffo merchant and environment explicitly');
  }
  const {WaffoPancake} = require('@waffo/pancake-ts');
  return new WaffoPancake({
    merchantId, privateKey: privateKeyFromFile(keyFile), environment,
    fetch: (url, options) => fetch(url, {...options, redirect:'error',signal:AbortSignal.timeout(10000)})
  });
}

module.exports = {paymentStatus,connect};
