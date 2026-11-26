package net.povstalec.sgjourney.client.models.block_entity;

import net.povstalec.sgjourney.common.sgjourney.GateVariantRules;
import com.mojang.blaze3d.vertex.PoseStack;
import com.mojang.blaze3d.vertex.VertexConsumer;

import net.minecraft.client.renderer.MultiBufferSource;
import net.povstalec.sgjourney.StargateJourney;
import net.povstalec.sgjourney.client.render.SGJourneyRenderTypes;
import net.povstalec.sgjourney.client.resourcepack.stargate_variant.ClientStargateVariants;
import net.povstalec.sgjourney.client.resourcepack.stargate_variant.MilkyWayStargateVariant;
import net.povstalec.sgjourney.common.block_entities.stargate.AbstractStargateEntity;
import net.povstalec.sgjourney.common.block_entities.stargate.MilkyWayStargateEntity;
import net.povstalec.sgjourney.common.config.ClientStargateConfig;
import net.povstalec.sgjourney.common.sgjourney.Address;
import net.povstalec.sgjourney.common.sgjourney.StargateInfo;
import net.povstalec.sgjourney.common.sgjourney.StargateVariant;

public class MilkyWayStargateModel extends GenericStargateModel<MilkyWayStargateEntity, MilkyWayStargateVariant>
{
	public MilkyWayStargateModel()
	{
		super((short) 39);
	}
	
	@Override
	public MilkyWayStargateVariant getClientVariant(MilkyWayStargateEntity stargate)
	{
		StargateVariant stargateVariant = ClientStargateVariants.getVariant(stargate);
		
		if(stargateVariant != null)
		{
			if(stargateVariant.isFound())
				return ClientStargateVariants.getMilkyWayStargateVariant(stargateVariant.clientVariant());
			else if(!stargateVariant.isMissing())
				stargateVariant.handleLocation(ClientStargateVariants.hasMilkyWayStargateVariant(stargateVariant.clientVariant()));
		}
		
		return ClientStargateVariants.getMilkyWayStargateVariant(stargate.defaultVariant());
	}
	
	@Override
	public void renderStargate(MilkyWayStargateEntity stargate, MilkyWayStargateVariant stargateVariant, float partialTick, PoseStack stack, MultiBufferSource source, 
			int combinedLight, int combinedOverlay)
	{
		VertexConsumer consumer = source.getBuffer(SGJourneyRenderTypes.stargate(stargateVariant.texture()));
		this.renderOuterRing(stack, consumer, source, combinedLight);
		
		this.renderSymbolRing(stargate, stargateVariant, stack, consumer, source, combinedLight, this.rotation);
		
		this.renderChevrons(stargate, stargateVariant, stack, source, combinedLight, combinedOverlay, StargateJourney.isIrisLoaded());
	}
	
	public void setRotation(float rotation)
	{
		this.rotation = rotation;
	}

	@Override
	protected boolean isPrimaryChevronOpen(MilkyWayStargateEntity stargate, MilkyWayStargateVariant stargateVariant)
	{
        return GateVariantRules.primaryChevronOpen(stargateVariant.stargateModel().movieChevronLocking(),
                ClientStargateConfig.movie_primary_chevron_opens.get(), stargate.isConnected(), stargate.isChevronOpen());
	}

	@Override
	protected boolean isPrimaryChevronBackRaised(MilkyWayStargateEntity stargate, MilkyWayStargateVariant stargateVariant)
	{
		if(!stargateVariant.stargateModel().raiseBackChevrons())
			return false;
		
		return isPrimaryChevronOpen(stargate, stargateVariant);
	}

	@Override
	protected boolean isPrimaryChevronLowered(MilkyWayStargateEntity stargate, MilkyWayStargateVariant stargateVariant)
	{
		return isPrimaryChevronOpen(stargate, stargateVariant);
	}

	@Override
	protected boolean isPrimaryChevronEngaged(MilkyWayStargateEntity stargate, MilkyWayStargateVariant stargateVariant)
	{
		if(!stargateVariant.stargateModel().movieChevronLocking() && stargate.isChevronOpen())
			return true;
		
		return super.isPrimaryChevronEngaged(stargate, stargateVariant);
	}
	
	@Override
	protected boolean isChevronOpen(MilkyWayStargateEntity stargate, MilkyWayStargateVariant stargateVariant, int chevronNumber)
	{
        if (!stargateVariant.stargateModel().movieChevronLocking())
            return false;
        int rendered = stargate.chevronsRendered();
        boolean encoded = chevronNumber <= rendered;
        boolean open = stargate.isChevronOpen();
        boolean atEnd = false;
        boolean selected = false;
        if (open && !(stargate.isConnected() && encoded))
        {
            Address address = stargate.getAddress();
            atEnd = stargate.getCurrentSymbol() == 0 || address.hasPointOfOriginOrMaxLength();
            if (!atEnd)
            {
                int next = stargate.isCurrentSymbol(address.symbolAt(address.regularSymbolCount() - 1)) ? rendered : rendered + 1;
                selected = AbstractStargateEntity.getChevron(stargate, chevronNumber) == AbstractStargateEntity.getChevron(stargate, next);
            }
        }
        return GateVariantRules.movieSideOpen(stargate.isConnected(), encoded, open, atEnd, selected);
	}

	@Override
	protected boolean isChevronBackRaised(MilkyWayStargateEntity stargate, MilkyWayStargateVariant stargateVariant, int chevronNumber)
	{
		if(!stargateVariant.stargateModel().raiseBackChevrons())
			return false;
		
		return isChevronOpen(stargate, stargateVariant, chevronNumber);
	}

	@Override
	protected boolean isChevronClosed(MilkyWayStargateEntity stargate, MilkyWayStargateVariant stargateVariant, int chevronNumber)
	{
        if (!stargateVariant.stargateModel().movieChevronLocking())
            return false;
        return GateVariantRules.movieSideLowered(isChevronOpen(stargate, stargateVariant, chevronNumber),
                ClientStargateConfig.alternate_movie_chevron_locking.get(), chevronNumber <= stargate.chevronsRendered());
	}
	
	@Override
	public StargateInfo.SymbolState symbolState(MilkyWayStargateEntity stargate, MilkyWayStargateVariant stargateVariant, int symbol)
	{
		if(GateVariantRules.encodingGlyph(stargate.isChevronOpen(), stargate.getCurrentSymbol(), symbol))
			return StargateInfo.SymbolState.ENCODING;
		
		return super.symbolState(stargate, stargateVariant, symbol);
	}
}
