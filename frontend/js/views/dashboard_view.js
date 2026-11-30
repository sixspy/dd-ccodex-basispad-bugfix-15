window.DashboardView = {
  props: ["summary"],
  template: `
  <div>
    <div class="panel">
      <div class="grid">
        <div class="kpi" v-for="k in cards" :key="k.label">
          <div class="label">{{ k.label }}</div>
          <div class="value">{{ k.value }}</div>
        </div>
      </div>
    </div>
    <div class="panel">
      <h3>产品骨架</h3>
      <p class="meta">量化纸面台按永续标的与策略簿下单撮合，资金费率与标记价同源入账，结算封批与强平队列互锁。</p>
    </div>
    <div class="panel">
      <h3>结算官方一致性</h3>
      <p class="meta" v-if="summary && summary.settle_official_consistent === false">
        <span class="tag bad">异常</span> 官方列与状态列不一致（疑似双官方残留），请到「结算封批」页核查。
      </p>
      <p class="meta" v-else>
        <span class="tag ok">一致</span> official 列 {{ officialCol }} · status 列 {{ officialStatus }}（跨表联查一致）。
      </p>
    </div>
  </div>`,
  computed: {
    officialCol() {
      return this.summary?.official_settle_batches ?? "-";
    },
    officialStatus() {
      return this.summary?.official_status_count ?? "-";
    },
    cards() {
      const s = this.summary || {};
      return [
        { label: "活跃标的", value: s.instruments ?? "-" },
        { label: "活跃策略簿", value: s.active_sleeves ?? "-" },
        { label: "未完成委托", value: s.open_tickets ?? "-" },
        { label: "成交笔数", value: s.fills ?? "-" },
        { label: "强平排队", value: s.queued_liquidations ?? "-" },
        { label: "草稿费率", value: s.draft_funding ?? "-" },
        { label: "锁定结算", value: s.locked_settle_batches ?? "-" },
        { label: "官方结算", value: s.official_settle_batches ?? "-" },
        { label: "官方状态行", value: s.official_status_count ?? "-" },
        { label: "官方一致", value: s.settle_official_consistent === false ? "否" : s.settle_official_consistent === true ? "是" : "-" },
        { label: "钱包余额合计", value: (s.wallet_balance_sum ?? 0).toFixed?.(2) ?? s.wallet_balance_sum },
        { label: "合计未实现盈亏", value: (s.aggregate_upnl ?? 0).toFixed?.(2) ?? s.aggregate_upnl },
      ];
    }
  }
};
