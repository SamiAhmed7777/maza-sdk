(() => {
    const config = window.wc.wcSettings.getSetting('mazapay_data', {});
    const label = 'MazaCoin (MAZA)';
    const details = window.wp.element.createElement('p', null,
        'Pay on the hosted MazaPay page. Confirmation may take several blocks.');
    window.wc.wcBlocksRegistry.registerPaymentMethod({
        name: 'mazapay', label, ariaLabel: label,
        content: details, edit: details,
        canMakePayment: () => config.available === true,
        supports: { features: ['products'] }
    });
})();
