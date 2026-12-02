const https = require('https');
const fs = require('fs');

const identifier = 'fd6e520dfe7f52f0119f35e4ea1bff96322dea17baed1373adde98e3e72ec358';

function get(url) {
  return new Promise((resolve, reject) => {
    https.get(url, (res) => {
      let data = '';
      res.on('data', chunk => data += chunk);
      res.on('end', () => resolve({ status: res.statusCode, data }));
    }).on('error', reject);
  });
}

(async () => {
  for (let i = 0; i < 60; i++) {
    const { status, data } = await get(`https://api.pylingual.io/get_progress?identifier=${identifier}`);
    console.log('Progress:', status, data);
    const json = JSON.parse(data);
    if (json.status === 'completed' || json.progress === 100) {
      break;
    }
    await new Promise(r => setTimeout(r, 5000));
  }

  // Try to download result
  const { status, data } = await get(`https://api.pylingual.io/download?identifier=${identifier}`);
  console.log('Download:', status, data.length);
  fs.writeFileSync('D:\\AI\\manju_agent\\.tmp_pylingual_result.json', data);
})();
