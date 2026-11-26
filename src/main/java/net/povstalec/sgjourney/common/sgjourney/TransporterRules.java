package net.povstalec.sgjourney.common.sgjourney;

/** Transporter rules shared by the Java mod and the generated Rust module. */
public final class TransporterRules
{
	public static final byte FULL_ID_LENGTH = 7;
	public static final byte MIN_SYMBOL = 1;
	public static final byte MAX_SYMBOL = 8;

	public static final int NO_ROUTE = 0;
	public static final int DIMENSIONAL = 1;
	public static final int SYSTEM_WIDE = 2;
	public static final int RELAYED_INTERSTELLAR = 3;
	public static final int RELAYED_INTERGALACTIC = 4;

	public static boolean acceptsIdLength(int length)
	{
		return length <= FULL_ID_LENGTH;
	}

	public static boolean isIdComplete(int length)
	{
		return length == FULL_ID_LENGTH;
	}

	public static boolean acceptsSymbol(int symbol)
	{
		return symbol >= MIN_SYMBOL && symbol <= MAX_SYMBOL;
	}

	public static int connectionType(boolean sameDimension, boolean sameRegion, boolean sameGalaxy, boolean relayAvailable)
	{
		if(sameDimension)
			return DIMENSIONAL;
		if(sameRegion)
			return SYSTEM_WIDE;
		if(!relayAvailable)
			return NO_ROUTE;
		if(sameGalaxy)
			return RELAYED_INTERSTELLAR;
		return RELAYED_INTERGALACTIC;
	}

	public static boolean withinDiscoveryRange(double distanceSquared, double maxDistanceSquared)
	{
		return distanceSquared <= maxDistanceSquared;
	}

	public static boolean networkRestricted(boolean restricted, boolean networksDisjoint)
	{
		return restricted && networksDisjoint;
	}

	public static int ringTransportHeight(int emptySpace)
	{
		if(emptySpace > 0)
			return Math.abs(emptySpace * 4) + 8;
		return Math.abs(emptySpace * 4);
	}

	public static int timeUntilRingTransport(int height, int waitTicks)
	{
		return ringHoverStartTicks(height, 4) + waitTicks;
	}

	public static boolean withinTransportRadius(double relativeX, double relativeZ, double radius)
	{
		return relativeX * relativeZ <= radius * radius;
	}

	public static int transportStart(int firstEndpointOffset, int secondEndpointOffset)
	{
		return Math.max(firstEndpointOffset, secondEndpointOffset);
	}

	public static boolean shouldTransport(int connectionTick, int start)
	{
		return connectionTick == start;
	}

	public static int endpointTick(int connectionTick, int start, int endpointOffset)
	{
		if(endpointOffset == start)
			return connectionTick;
		return Math.max(connectionTick - (start - endpointOffset), -1);
	}

	public static boolean shouldFinish(int nextConnectionTick, int start)
	{
		return nextConnectionTick >= 2 * start;
	}
	
	public static int ringHoverHeight(int transportHeight, int ringNumber)
	{
		return transportHeight - 2 * ringNumber;
	}
	
	public static int ringHoverStartTicks(int transportHeight, int ringNumber)
	{
		return 6 * ringNumber + ringHoverHeight(transportHeight, ringNumber);
	}
	
	public static float absoluteRingHeight(int hoverDuration, int transportHeight, float progress, int ringNumber)
	{
		if(progress < (float) (6 * ringNumber))
			return 0F;
		
		int hoverHeight = ringHoverHeight(transportHeight, ringNumber);
		int hoverStartTicks = ringHoverStartTicks(transportHeight, ringNumber);
		if(progress < (float) hoverStartTicks)
			return progress - (float) (6 * ringNumber);
		
		int hoverEndTicks = hoverStartTicks + hoverDuration + 6 * (4 - ringNumber);
		if(progress < (float) hoverEndTicks)
			return (float) hoverHeight;
		
		int totalTicks = hoverEndTicks + hoverHeight;
		if(progress < (float) totalTicks)
			return (float) totalTicks - progress;
		return 0F;
	}
	
	public static float ringHeight(int emptySpace, int hoverDuration, int transportHeight, float progress, int ringNumber)
	{
		float height = absoluteRingHeight(hoverDuration, transportHeight, progress, ringNumber);
		if(emptySpace >= 0)
			return 4F * height;
		return -4F * height;
	}

	public static long distanceEnergyCost(double distance, long distanceCost, int efficiency)
	{
		long energyCost = Math.round(distance * distanceCost / efficiency);
		return Math.max(energyCost, 1L);
	}

	public static long totalEnergyCost(long baseCost, long distanceCost, long connectionTypeCost)
	{
		return baseCost + distanceCost + connectionTypeCost;
	}

	public static double estimateMaxRange(long energy, long baseCost, long distanceCost, int efficiency)
	{
		if(distanceCost == 0)
			return Double.POSITIVE_INFINITY;
		return Math.max(0, (double) (energy - baseCost) / distanceCost * efficiency);
	}
}
