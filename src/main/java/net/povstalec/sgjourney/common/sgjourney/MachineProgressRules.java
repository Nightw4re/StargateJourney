package net.povstalec.sgjourney.common.sgjourney;

/** One server tick of a recipe machine, independent of its inventory and energy adapters. */
public final class MachineProgressRules
{
	public static int action(boolean hasRecipe, boolean canOutput, int progress, int total, boolean hasEnergy)
	{
		if(!hasRecipe || !canOutput)
			return 0; // Reset
		if(progress >= total)
			return 3; // Try output, then consume ingredients and reset on success
		if(hasEnergy)
			return 2; // Spend energy and advance
		return 1; // Keep progress while waiting for energy
	}

	public static boolean generatorCanStore(long stored, long capacity, boolean canReceive)
	{
		return stored < capacity && canReceive;
	}

	/** Decide how the active generator advances before it offers energy to neighbours. */
	public static int generatorAction(boolean active, boolean fueled, int progress, long total, boolean canStore)
	{
		if(!active)
			return 0;
		if(fueled && progress == 0)
			return 1; // Consume one unit and begin the reaction
		if(progress > 0 && progress < total && canStore)
			return 2; // Advance the current reaction
		if(progress >= total)
			return 3; // Leave a tick between reactions
		return 0;
	}
}
