export const clearingBoardView = `
<section class="view clearing-board" v-if="tab===0">
  <header class="view-head"><h2>出清看板</h2><p class="muted">边际电价、叠供阶梯与演算痕迹；试算簿与正式封存链分账</p></header>
  <div class="toolbar">
    <select v-model.number="selectedPeriod" @change="loadPeriodBoard">
      <option v-for="p in periods" :key="p.id" :value="p.id">{{ p.trade_date }} {{ p.period_code }}</option>
    </select>
    <button class="btn accent" v-if="canDispatch" @click="doCloseGate">关申报闸</button>
    <label class="mode-check"><input type="checkbox" :checked="runMode==='trial'" @change="setRunMode('trial', $event)"/> 试算模式</label>
    <label class="mode-check"><input type="checkbox" :checked="runMode==='formal'" @change="setRunMode('formal', $event)"/> 封存链模式</label>
    <button class="btn" v-if="canDispatch && runMode==='formal'" @click="doFormalRun">正式出清</button>
    <button class="btn ghost" v-if="canDispatch && runMode==='trial'" @click="doTrialRun">试算出清</button>
    <button class="btn" v-if="canDispatch && runMode==='formal'" @click="doSealLatest">封存最近快照</button>
  </div>
  <p class="hint">试算与封存链互斥勾选：试算出清只落试算簿，封存链模式才产生正式封存候选，正式封存区零增由服务端把关。</p>
  <div class="kpi-grid" v-if="board">
    <motion-card v-for="k in boardKpis" :key="k.label" :label="k.label" :value="k.value"/>
  </div>
  <svg class="merit-svg" viewBox="0 0 480 200" v-if="meritPolyline">
    <polyline :points="meritPolyline" fill="none" stroke="#48f2b5" stroke-width="2"/>
  </svg>
  <h3>试算簿（不冒充封存链）</h3>
  <table class="data-table compact" v-if="board">
    <thead><tr><th>时间</th><th>边际价</th><th>出清量</th><th>账别</th><th>可封存</th></tr></thead>
    <tbody>
      <tr v-if="trialSnap">
        <td>{{ trialSnap.created_at }}</td><td class="num">{{ trialSnap.marginal_price }}</td>
        <td class="num">{{ trialSnap.total_cleared_mwh }}</td><td>{{ trialSnap.ledger_kind }}</td>
        <td>{{ trialSnap.sealable ? '是' : '否' }}</td>
      </tr>
      <tr v-else><td colspan="5" class="muted">本时段暂无试算跑次</td></tr>
    </tbody>
  </table>
  <h3>正式封存链</h3>
  <table class="data-table" v-if="board">
    <thead><tr><th>时间</th><th>边际价</th><th>出清量</th><th>快照状态</th><th>可封存</th></tr></thead>
    <tbody>
      <tr v-if="latestSnap">
        <td>{{ latestSnap.created_at }}</td><td class="num">{{ latestSnap.marginal_price }}</td>
        <td class="num">{{ latestSnap.total_cleared_mwh }}</td><td>{{ latestSnap.snapshot_status }}</td>
        <td>{{ latestSnap.sealable ? '是' : '否' }}</td>
      </tr>
      <tr v-else><td colspan="5" class="muted">本时段暂无正式封存快照</td></tr>
    </tbody>
  </table>
  <table class="data-table"><thead><tr><th>时间</th><th>模式</th><th>边际价</th><th>出清量</th></tr></thead>
    <tbody><tr v-for="r in clearingRuns" :key="r.id"><td>{{r.created_at}}</td><td>{{r.run_mode}}</td><td class="num">{{r.marginal_price}}</td><td class="num">{{r.total_cleared_mwh}}</td></tr></tbody>
  </table>
</section>`;
